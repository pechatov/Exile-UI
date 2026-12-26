from pathlib import Path
import runpy
import shutil
import subprocess
import unittest


PATCH = runpy.run_path(str(Path(__file__).parents[1] / "desktop/patch-linux-input.py"))


class ExchangeTests(unittest.TestCase):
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
