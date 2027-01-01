#!/usr/bin/env python3
"""Patch Exiled Exchange 2 v1.0.104 for XWayland input, focus and unique item lookup."""
import json
from pathlib import Path
import shutil
import struct
import sys

ASAR = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / '.local/share/exiled-exchange-2/extracted-1.0.104/resources/app.asar'
BACKUP = ASAR.with_suffix('.asar.orig')
RENDERER = 'assets/index-BllZIRA2.js'


def read_asar(path: Path):
    raw = path.read_bytes()
    pickle_hdr_size, header_size, header_str_size, json_len = struct.unpack('<IIII', raw[:16])
    header = json.loads(raw[16:16 + json_len].decode('utf-8'))
    payload_offset = 8 + header_size
    return header, raw[payload_offset:]


def collect_files(node, prefix=''):
    files = []
    for name, entry in node.get('files', {}).items():
        rel = f'{prefix}/{name}' if prefix else name
        if 'files' in entry:
            files.extend(collect_files(entry, rel))
        else:
            files.append((rel, entry))
    return files


def build_asar(header, blobs: dict):
    # Rebuild offsets deterministically for all packed files
    new_payload = bytearray()

    def walk(node, prefix=''):
        for name, entry in node.get('files', {}).items():
            rel = f'{prefix}/{name}' if prefix else name
            if 'files' in entry:
                walk(entry, rel)
            elif entry.get('unpacked'):
                continue
            else:
                data = blobs[rel]
                entry['offset'] = str(len(new_payload))
                entry['size'] = len(data)
                if 'integrity' in entry:
                    import hashlib
                    block_size = entry['integrity'].get('blockSize', 4194304)
                    entry['integrity']['hash'] = hashlib.sha256(data).hexdigest()
                    entry['integrity']['blocks'] = [
                        hashlib.sha256(data[i:i + block_size]).hexdigest()
                        for i in range(0, len(data), block_size)
                    ] or [hashlib.sha256(b'').hexdigest()]
                new_payload.extend(data)

    walk(header)
    hdr_bytes = json.dumps(header, separators=(',', ':')).encode('utf-8')
    # Chromium Pickle alignment: 4-byte aligned string + 4-byte length prefix
    pad = (4 - (len(hdr_bytes) % 4)) % 4
    padded_hdr = hdr_bytes + (b'\x00' * pad)
    header_str_size = 4 + len(padded_hdr)
    header_size = 4 + header_str_size
    prefix = struct.pack('<IIII', 4, header_size, header_str_size, len(hdr_bytes))
    return prefix + padded_hdr + bytes(new_payload)


PRICE_REQUEST = r"""
function eeSessionCopy(owner, mods) {
    if (owner.copyPending || !process.env.EXILE_UI_COMMANDS ||
        !(process.env.EXILE_UI_ACTIONS || "").split(",").includes("price")) {
        return Promise.reject(new Error("No active price request"));
    }
    owner.copyPending = true;
    const alt = String(mods).includes("Alt"), shift = String(mods).includes("Shift");
    const mode = alt && shift ? "price_both" : alt ? "price_alt" : shift ? "price_shift" : "price";
    const stamp = process.hrtime.bigint() / 1000000n;
    return new Promise((resolve, reject) => {
        const conn = require("net").createConnection(process.env.EXILE_UI_COMMANDS);
        let text = "";
        conn.setEncoding("utf8");
        conn.setTimeout(1500, () => conn.destroy(new Error("Price timeout")));
        conn.on("error", reject);
        conn.on("connect", () => conn.write(process.env.EXILE_UI_SESSION + " " + stamp + " " + mode + "\n"));
        conn.on("data", chunk => {
            text += chunk;
            if (text.length > 65536) conn.destroy(new Error("Oversized item"));
        });
        conn.on("end", () => {
            if (!owner.overlay?.isInteractable && Kc(text)) resolve(text);
            else reject(new Error("Price request cancelled"));
        });
        conn.on("close", () => reject(new Error("Closed")));
    }).finally(() => {owner.copyPending = false});
}

function eeManagedPrice(owner, action) {
    const target = action.action;
    const position = Ji.screen.getCursorScreenPoint();
    eeSessionCopy(owner, owner.gameConfig.showModsKey).then(text => {
        owner.areaTracker.removeListeners();
        owner.server.sendEventTo("last-active", {name:"MAIN->CLIENT::item-text",
            payload:{target:target.target, clipboard:text, position, focusOverlay:!!target.focusOverlay}});
        if (target.focusOverlay && owner.overlay.wasUsedRecently) owner.overlay.assertOverlayActive();
    }).catch(() => {});
}

function eeRegisterShortcut(owner, action, callback) {
    if (process.env.POE2_GAMESCOPE_OVERLAY === "1" && process.env.XDG_RUNTIME_DIR &&
        action.shortcut === "Ctrl + D" && action.action.type === "copy-item") {
        // Hyprland consumes D before Wine can poll it. A touch carries no item data.
        const fs = require("fs");
        const managed = process.env.EXILE_UI_MANAGED === "1";
        if (managed && owner.priceWatcher) return true;
        const file = require("path").join(process.env.XDG_RUNTIME_DIR, "ee2-poe2-price");
        try {
            owner.priceWatcher?.close();
            fs.closeSync(fs.openSync(file, "a", 0o600));
            let last = fs.statSync(file, {bigint:true}).mtimeNs;
            owner.priceWatcher = fs.watch(file, event => {
                if (event !== "change") return;
                const stamp = fs.statSync(file, {bigint:true, throwIfNoEntry:false})?.mtimeNs;
                if (!stamp || stamp === last) return;
                last = stamp;
                if (Math.abs(Date.now() - Number(stamp / 1000000n)) >= 250) return;
                if (managed) eeManagedPrice(owner, action);
                else if (owner.poeWindow.isActive) callback("file");
            });
            return true;
        } catch (error) {
            console.warn("Exchange price requests unavailable", error.message);
            return false;
        }
    }
    return Ji.globalShortcut.register(S0(action.shortcut), callback);
}
"""


def patch_main_js(src: str) -> str:
    # Gamescope delivers physical releases independently of uIOhook's
    # synthetic key-ups. Leave the shortcut alone until its grab ends.
    helper = Path(__file__).with_name("exchange_copy.py").read_text(encoding="utf-8")
    events = Path(__file__).parents[1] / "integration/input_events.py"
    helper = helper.replace("from input_events import report", events.read_text(encoding="utf-8"))
    changes = [
        ('l.action.type==="toggle-overlay")}register(){for(let t of this.actions)',
         'l.action.type==="toggle-overlay");'
         'if(process.env.EXILE_UI_MANAGED==="1"&&process.env.POE2_GAMESCOPE_OVERLAY==="1"){'
         'this.priceWatcher?.close();this.priceWatcher=null;'
         'const price=this.actions.find(a=>a.shortcut==="Ctrl + D"&&a.action.type==="copy-item");'
         'if(price)eeRegisterShortcut(this,price,()=>{})}}register(){for(let t of this.actions)'),
        ('Ji.globalShortcut.register(S0(t.shortcut),()=>{', 'eeRegisterShortcut(this,t,eeSource=>{'),
        ('unregister(){Ji.globalShortcut.unregisterAll()}',
         'unregister(){if(process.env.EXILE_UI_MANAGED!=="1"){this.priceWatcher?.close();this.priceWatcher=null}'
         'Ji.globalShortcut.unregisterAll()}'),
        ('if(this.logKeys&&this.logger.write(`debug [Shortcuts] Action type:',
         'const waitForD=process.env.POE2_GAMESCOPE_OVERLAY==="1"&&'
         't.shortcut==="Ctrl + D"&&t.action.type==="copy-item";'
         'const managedCopy=process.env.EXILE_UI_MANAGED==="1"&&t.action.type==="copy-item";'
         'if(waitForD&&this.clipboard.isPolling)return;'
         'if(!waitForD&&!managedCopy){if(this.logKeys&&this.logger.write(`debug [Shortcuts] Action type:'),
        ('});if(t.action.type==="toggle-overlay")this.areaTracker',
         '});}if(t.action.type==="toggle-overlay")this.areaTracker'),
        ('async readItemText(){', 'async readItemText(timeout=yk){'),
        ('this.elapsed<yk?', 'this.elapsed<timeout?'),
        ('this.clipboard.readItemText().then(',
         '(managedCopy?eeSessionCopy(this,this.gameConfig.showModsKey):this.clipboard.readItemText(waitForD?1600:yk)).then('),
        ('bk(t.keepModKeys?',
         'managedCopy?void 0:waitForD?require("child_process").spawn("/usr/bin/python3",'
         f'["-c",{json.dumps(helper)},this.gameConfig.showModsKey,'
         'String(Date.now()+1200),eeSource==="file"?"file":"shortcut"],'
         '{stdio:["ignore","ignore","inherit"]}).unref():bk(t.keepModKeys?'),
    ]
    for old, new in changes:
        if src.count(old) != 1:
            raise ValueError(f'Unexpected Exchange shortcut code: {old}')
        src = src.replace(old, new, 1)

    # 1. Patch bk() (pressKeysToCopyItemText) for Linux/XWayland/Wine 45ms hold via xdotool
    old_bk = (
        'function bk(e=[],t){t="Ctrl";let r=f0("Ctrl + C",t).split(" + ");'
        'r=r.filter(i=>i!=="C"),process.platform!=="darwin"&&(r=r.filter(i=>!e.includes(i)));'
        'for(let i of r)Ce.uIOhook.keyToggle(Ce.UiohookKey[i],"down");'
        'Ce.uIOhook.keyTap(Ce.UiohookKey.C),'
        'setTimeout(()=>{r.reverse();for(let i of r)Ce.uIOhook.keyToggle(Ce.UiohookKey[i],"up")},10)}'
    )
    new_bk = (
        'function bk(e=[],t){'
        'if(process.platform==="linux"){'
        'let r=f0("Ctrl + C",t).split(" + ").filter(i=>i!=="C"),'
        'm={Ctrl:"Control_R",Alt:"Alt_R",Shift:"Shift_R"},'
        'ks=r.map(i=>m[i]).filter(Boolean);'
        'if(!ks.includes("Control_R"))ks.unshift("Control_R");'
        'let a=["keyup","Control_L","keyup","Alt_L","keyup","Shift_L","keyup","d","keyup","e","sleep","0.02"];'
        'for(let k of ks)a.push("keydown",k);'
        'a.push("sleep","0.025","keydown","c","sleep","0.045","keyup","c");'
        'for(let k of [...ks].reverse())a.push("keyup",k);'
        'try{require("child_process").spawn("xdotool",a,{stdio:"ignore"}).unref();return}catch{}'
        '}'
        + old_bk[len('function bk(e=[],t){'):]
    )
    if src.count(old_bk) != 1:
        raise ValueError('Could not locate bk() in main.js')
    src = src.replace(old_bk, new_bk, 1)

    # 2. Patch p0() (typeInChat, e.g. F5 /hideout, F9 /exit) for Linux/XWayland/Wine via xdotool
    old_p0 = (
        'function p0(e,t,r){r.restoreShortly(i=>{let n=zc.default.platform==="darwin"?[K.UiohookKey.Meta]:[K.UiohookKey.Ctrl];'
        'e.startsWith(Eo)?(e=e.slice(`${Eo} `.length),i.writeText(e),K.uIOhook.keyTap(K.UiohookKey.Enter,n)):'
        'e.endsWith(Eo)?(e=e.slice(0,-Eo.length),i.writeText(e),K.uIOhook.keyTap(K.UiohookKey.Enter,n),K.uIOhook.keyTap(K.UiohookKey.Home),K.uIOhook.keyTap(K.UiohookKey.Home),K.uIOhook.keyTap(K.UiohookKey.Delete)):'
        '(i.writeText(e),K.uIOhook.keyTap(K.UiohookKey.Enter),vk.includes(e[0])||K.uIOhook.keyTap(K.UiohookKey.A,n)),'
        'K.uIOhook.keyTap(K.UiohookKey.V,n),t&&(K.uIOhook.keyTap(K.UiohookKey.Enter),K.uIOhook.keyTap(K.UiohookKey.Enter),K.uIOhook.keyTap(K.UiohookKey.ArrowUp),K.uIOhook.keyTap(K.UiohookKey.ArrowUp),K.uIOhook.keyTap(K.UiohookKey.Escape))})}'
    )
    new_p0 = (
        'function p0(e,t,r){r.restoreShortly(i=>{'
        'if(zc.default.platform==="linux"){'
        'let a=["sleep","0.03","key","--delay","35"];'
        'e.startsWith(Eo)?(e=e.slice(`${Eo} `.length),i.writeText(e),a.push("Control_R+Return")):'
        'e.endsWith(Eo)?(e=e.slice(0,-Eo.length),i.writeText(e),a.push("Control_R+Return","Home","Home","Delete")):'
        '(i.writeText(e),a.push("Return"),vk.includes(e[0])||a.push("Control_R+a"));'
        'a.push("Control_R+v");'
        't&&a.push("Return","Return","Up","Up","Escape");'
        'try{require("child_process").spawn("xdotool",a,{stdio:"ignore"}).unref();return}catch{}'
        '}'
        + old_p0[len('function p0(e,t,r){r.restoreShortly(i=>{'):]
    )
    if src.count(old_p0) != 1:
        raise ValueError('Could not locate p0() in main.js')
    src = src.replace(old_p0, new_p0, 1)

    # 3. Patch Vc() (stashSearch) for Linux/XWayland/Wine via xdotool
    old_yc = (
        'function Vc(e,t,r){t.restoreShortly(i=>{r.assertGameActive(),i.writeText(e),'
        'K.uIOhook.keyTap(K.UiohookKey.F,[K.UiohookKey.Ctrl]),'
        'K.uIOhook.keyTap(K.UiohookKey.V,[zc.default.platform==="darwin"?K.UiohookKey.Meta:K.UiohookKey.Ctrl]),'
        'K.uIOhook.keyTap(K.UiohookKey.Enter)})}'
    )
    new_yc = (
        'function Vc(e,t,r){t.restoreShortly(i=>{r.assertGameActive(),i.writeText(e);'
        'if(zc.default.platform==="linux"){'
        'try{require("child_process").spawn("xdotool",["sleep","0.04","key","--delay","35","Control_R+f","Control_R+v","Return"],{stdio:"ignore"}).unref();return}catch{}'
        '}'
        + old_yc.split('i.writeText(e),', 1)[1]
    )
    if src.count(old_yc) != 1:
        raise ValueError('Could not locate Vc() in main.js')
    src = src.replace(old_yc, new_yc, 1)

    # 4. Patch OverlayWindow blur handling so clicking back into PoE2 restores poeWindow.isActive
    #    and re-registers globalShortcuts even when X11 _NET_ACTIVE_WINDOW did not change.
    old_win = 'this.window.webContents.on("before-input-event",this.handleExtraCommands)'
    new_win = (
        'this.window.on("blur",()=>{this.isInteractable&&(this.isInteractable=!1,this.poeWindow.isActive=!0,this.onGameActive())}),'
        'this.window.webContents.on("before-input-event",this.handleExtraCommands)'
    )
    if src.count(old_win) != 1:
        raise ValueError('Could not locate OverlayWindow setup in main.js')
    src = src.replace(old_win, new_win, 1)

    return src + "\n" + PRICE_REQUEST


# Xt and Nr look up bundled items by reference and translated name respectively.
# Trade supplies the exact name/base pair but no armour ranges or dimensions.
UNIQUE_HELPERS = """
function eeUniqueVariants(items, base) {
    if (!items?.[0]?.unique || !base) return items;
    const exact = items.filter(item => item.unique.base === base);
    if (exact.length) return exact;
    const ref = Nr("ITEM", base)?.[0]?.refName;
    return items.filter(item => item.unique.base === ref);
}

function eeUniqueBase(base) {
    const exact = Xt("ITEM", base)?.[0];
    if (exact) return exact;
    const original = base.replace(/^(Runemastered|Runeforged) /, "");
    const category = original !== base ? Xt("ITEM", original)?.[0]?.craftable?.category : undefined;
    return {name: base, refName: base, craftable: {category: category ?? $.Unknown}};
}
"""


def patch_renderer_js(src: str) -> str:
    # 1.0.104 checks Trade before filtering local uniques by base. A changed
    # base can leave an empty list or silently select an outdated variant.
    variants = (
        'if(e[0].unique){const n=e.filter(r=>r.unique.base===t.baseType);'
        'if(n?.length)e=n;else if(t.baseType){const r=Nr("ITEM",t.baseType);'
        'r?.length&&(e=e.filter(i=>i.unique.base===r[0].refName))}}'
    )
    trade = (
        '!e?.length&&(e=nm({name:t.name,category:t.category,rarity:t.rarity,'
        'baseType:t.baseType}),!e?.length))return En("item.unknown");'
    )
    if src.count(trade + variants) != 1:
        raise ValueError('Unexpected unique variant lookup in Exchange 1.0.104')
    src = src.replace(trade + variants, 'e=eeUniqueVariants(e,t.baseType),' + trade)

    # Keep the fallback local to unique items in the parser, filters and price UI.
    for owner, count in [('t.info', 4), ('t.itemBase', 1)]:
        base = f'{owner}.unique.base'
        lookup = f'Xt("ITEM",{base})[0]'
        if src.count(lookup) != count:
            raise ValueError(f'Unexpected number of {lookup} calls in Exchange 1.0.104')
        src = src.replace(lookup, f'eeUniqueBase({base})')
    # Mageblood may have no recognised Legacy modifiers. The duplicate
    # filter reads the first Legacy's trade ID, so omit it in that case.
    duplicates = 'function tD(t,e,n){const r={type:"count",filters:[]},i=e.filter'
    if src.count(duplicates) != 1:
        raise ValueError('Unexpected Mageblood duplicate filter in Exchange 1.0.104')
    src = src.replace(duplicates, duplicates.replace('{const r=', '{if(!e.length)return;const r='))
    return UNIQUE_HELPERS + src


def patched_archive(original):
    header, payload = read_asar(original)
    blobs = {}
    for rel, entry in collect_files(header):
        if entry.get('unpacked'):
            continue
        off = int(entry['offset'])
        sz = int(entry['size'])
        blobs[rel] = payload[off:off + sz]
    package = json.loads(blobs['package.json'])
    if package.get('name') != 'exiled-exchange-2' or package.get('version') != '1.0.104':
        raise ValueError('Expected Exiled Exchange 2 v1.0.104')
    main_js = blobs['main.js'].decode('utf-8')
    patched = patch_main_js(main_js)
    blobs['main.js'] = patched.encode('utf-8')
    blobs[RENDERER] = patch_renderer_js(blobs[RENDERER].decode('utf-8')).encode('utf-8')
    return build_asar(header, blobs)


def main():
    if not BACKUP.exists():
        shutil.copy2(ASAR, BACKUP)
    tmp = ASAR.with_suffix('.asar.tmp')
    tmp.write_bytes(patched_archive(BACKUP))
    tmp.replace(ASAR)
    print(f'Successfully patched {ASAR} (main.js and {RENDERER})')


if __name__ == '__main__':
    main()
