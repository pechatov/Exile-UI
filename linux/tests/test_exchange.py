from pathlib import Path
import runpy
import shutil
import subprocess
import unittest


PATCH = runpy.run_path(str(Path(__file__).parents[1] / "desktop/patch-linux-input.py"))


class ExchangeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_hdr_registers_a_single_price_watcher_without_an_x11_shortcut(self):
        subprocess.run(["node", "-"], check=True, timeout=8, input=PATCH["PRICE_REQUEST"] + r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const dir = fs.mkdtempSync(require("path").join(require("os").tmpdir(), "watch-test-"));
Object.assign(process.env, {EXILE_UI_MANAGED:"1", POE2_GAMESCOPE_OVERLAY:"1", XDG_RUNTIME_DIR:dir});
const owner = {};
const action = {shortcut:"Ctrl + D", action:{type:"copy-item"}};
const file = dir + "/ee2-poe2-price";
let count = 0;
eeManagedPrice = (o, a) => {
    assert.equal(o, owner);
    assert.equal(a, action);
    count++;
};
try {
    assert(eeRegisterShortcut(owner, action, assert.fail));
    const watch = owner.priceWatcher;
    assert(eeRegisterShortcut(owner, action, assert.fail));
    assert.equal(owner.priceWatcher, watch);
    const earlier = new Date(Date.now() - 10000);
    fs.utimesSync(file, earlier, earlier);
    watch.emit("change", "change");
    assert.equal(count, 0);
    const now = new Date();
    fs.utimesSync(file, now, now);
    watch.emit("change", "change");
    watch.emit("change", "change");
    assert.equal(count, 1);
} finally {
    owner.priceWatcher?.close();
    fs.rmSync(dir, {recursive:true, force:true});
}
""", text=True)

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_price_session_one_message_per_press_and_no_legacy_fallback(self):
        subprocess.run(["node", "-"], check=True, timeout=8, input=PATCH["PRICE_REQUEST"] + r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const dir = fs.mkdtempSync(require("path").join(require("os").tmpdir(), "exchange-test-"));
const file = dir + "/commands";
const requests = [];
const Kc = text => text.startsWith("Item Class: Rings\n");
const owner = {overlay: {isInteractable: false}};
const server = require("net").createServer(conn => {
    conn.once("data", data => {
        requests.push(data.toString());
        conn.end("Item Class: Rings\nRarity: Rare\nTest");
    });
});
server.listen(file, async () => {
    try {
        process.env.EXILE_UI_SESSION = "ab".repeat(16);
        process.env.EXILE_UI_COMMANDS = file;
        process.env.EXILE_UI_ACTIONS = "alt,price";
        const first = eeSessionCopy(owner, "Alt + Shift");
        await assert.rejects(eeSessionCopy(owner, "Alt"));
        assert.match(await first, /^Item Class: Rings/);
        assert.equal(requests.length, 1);
        assert.match(requests[0], /^(ab){16} \d+ price_both\n$/);
        owner.overlay.isInteractable = true;
        await assert.rejects(eeSessionCopy(owner, ""));
        process.env.EXILE_UI_ACTIONS = "alt";
        await assert.rejects(eeSessionCopy(owner, ""));
        assert.equal(requests.length, 2);
        assert.equal(owner.copyPending, false);
    } finally {
        server.close(() => fs.rmSync(dir, {recursive:true, force:true}));
    }
});
""", text=True)

    def test_unexpected_renderer_is_rejected(self):
        with self.assertRaises(ValueError):
            PATCH["patch_renderer_js"]("")

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_unique_lookup(self):
        subprocess.run(["node", "-"], check=True, input=PATCH["UNIQUE_HELPERS"] + """
const assert = require("node:assert/strict");
const $ = {CrestShield: "CrestShield", Unknown: "Unknown"};
const known = {refName: "Deified Crest Shield", craftable: {category: $.CrestShield}, armour: {ar: [145, 145]}};
const Xt = (ns, base) => base === known.refName ? [known] : undefined;
const Nr = (ns, base) => base === "Translated Shield" ? [known] : undefined;

const aegis = eeUniqueBase("Runemastered Deified Crest Shield");
assert.equal(aegis.name, "Runemastered Deified Crest Shield");
assert.equal(aegis.refName, aegis.name);
assert.equal(aegis.craftable.category, $.CrestShield);
assert.equal(aegis.armour, undefined);
assert.equal(eeUniqueBase("Loaded Belt").craftable.category, $.Unknown);
assert.equal(eeUniqueBase(known.refName), known);

const variants = [{unique: {base: known.refName}}, {unique: {base: "Other"}}];
assert.deepEqual(eeUniqueVariants(variants, "Other"), [variants[1]]);
assert.deepEqual(eeUniqueVariants(variants, "Translated Shield"), [variants[0]]);
// Empty results must reach the original Trade lookup.
assert.deepEqual(eeUniqueVariants(variants, "New Base"), []);
assert.equal(eeUniqueVariants(undefined, "New Base"), undefined);
assert.equal(eeUniqueVariants(variants, undefined), variants);
assert.deepEqual(eeUniqueVariants([known], "Other"), [known]);
""", text=True)


class GamescopeCopyTests(unittest.TestCase):
    def setUp(self):
        import importlib.util
        from unittest.mock import Mock

        path = Path(__file__).parents[1] / "desktop/exchange_copy.py"
        spec = importlib.util.spec_from_file_location("exchange_copy", path)
        self.helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.helper)
        self.helper.host_active = Mock(return_value=True)
        self.helper.time = Mock()
        self.helper.time.monotonic.return_value = 1
        self.events = []

    def replay(self, states):
        samples = iter(states)
        return self.helper.copy_item(
            lambda: next(samples), lambda key, down: self.events.append((key, down)),
            [("Control_R", 4), ("Alt_R", 8)], 2,
        )

    def test_both_release_orders(self):
        idle = (False, 0)
        for last in [(True, 0), (False, 4)]:
            self.events.clear()
            self.assertTrue(self.replay([(True, 4), last, idle, idle, idle, (False, 4), (False, 12)]))
            self.assertEqual(self.events, [
                ("Control_R", True), ("Alt_R", True), ("c", True),
                ("c", False), ("Alt_R", False), ("Control_R", False),
            ])

    def test_lost_modifiers_cannot_send_plain_c(self):
        idle = (False, 0)
        self.assertFalse(self.replay([idle, idle, idle, (False, 4), idle]))
        self.assertEqual(self.events, [
            ("Control_R", True), ("Alt_R", True), ("Alt_R", False), ("Control_R", False),
        ])

    def test_focus_loss_and_timeout(self):
        self.assertFalse(self.replay([None]))
        self.helper.host_active.return_value = False
        self.helper.time.monotonic.side_effect = [1, 2]
        self.assertFalse(self.replay([(False, 0)]))
        self.assertEqual(self.events, [])

    def test_retry_only_for_missing_copy_on_same_item(self):
        from unittest.mock import Mock

        mods = [("Control_R", 4), ("Alt_R", 8)]
        for changed, moved, attempts in [(False, False, 2), (True, False, 1), (False, True, 1)]:
            self.helper.copy_item = Mock(return_value=True)
            owner = Mock(return_value=1)
            sample = Mock(return_value=None if moved else (False, 0))
            if changed:
                owner.side_effect = [1, 2]
            self.helper.copy_with_fallback(sample, None, mods, 2, owner)
            self.assertEqual(self.helper.copy_item.call_count, attempts)
            if attempts == 2:
                self.assertEqual(self.helper.copy_item.call_args.args[2], mods[:1])

    def test_each_shortcut_uses_a_fresh_game_pointer(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import importlib.util

        if not importlib.util.find_spec("Xlib"):
            self.skipTest("requires python-xlib")
        display, game = Mock(), Mock()
        display.get_input_focus.return_value.focus = game
        display.query_keymap.return_value = bytes(32)
        for x, y in [(923, 435), (1134, 429), (2398, 1230)]:
            game.query_pointer.return_value = SimpleNamespace(root_x=x, root_y=y, mask=16)
            sample = self.helper.pointer_sample(game, display, 40)
            self.assertEqual(sample(), (False, 0))
            game.query_pointer.return_value = SimpleNamespace(root_x=x+70, root_y=y, mask=16)
            self.assertIsNone(sample())


class PriceRequestTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_request_only_when_game_active(self):
        import tempfile

        with tempfile.TemporaryDirectory() as runtime:
            subprocess.run(["node", "-", runtime], check=True, timeout=5, text=True,
                           input=PATCH["PRICE_REQUEST"] + """
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");
const {execFileSync} = require("child_process");
const owner = {poeWindow: {isActive: true}};
const Ji = {globalShortcut: {register: () => true}}, S0 = x => x;
const action = {shortcut: "Ctrl + D", action: {type: "copy-item"}};
const file = path.join(process.argv[2], "ee2-poe2-price");
process.env.XDG_RUNTIME_DIR = process.argv[2];
process.env.POE2_GAMESCOPE_OVERLAY = "0";
eeRegisterShortcut(owner, action, () => {});
assert.equal(fs.existsSync(file), false);
process.env.POE2_GAMESCOPE_OVERLAY = "1";
let calls = 0;
eeRegisterShortcut(owner, action, () => ++calls);
execFileSync("touch", ["-c", file]);
setTimeout(() => {
    assert.equal(calls, 1);
    owner.poeWindow.isActive = false;
    execFileSync("touch", ["-c", file]);
    setTimeout(() => {
        owner.priceWatcher.close();
        assert.equal(calls, 1);
    }, 75);
}, 75);
""")
