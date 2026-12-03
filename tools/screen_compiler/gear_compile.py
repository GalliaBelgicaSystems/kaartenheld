#!/usr/bin/env python3
"""
gear_compile.py - Travel gear JSON to C tables for the Game Boy RPG.

gear/<slot>.json (tiers with price/usage/effect params) is the single
source of truth for travel-gear tuning.  This compiler validates the
tuning and emits generated headers (one per reading bank -- banks
cannot share ROM data, so each inclusion emits its own copy):

  src/game/gear_tiers_generated.h  tier counts only (no data: every
                                   bank includes this at zero ROM cost)
  src/game/gear_shop_generated.h   tier counts + per-tier PRICES
                                   (bank-8 supply shop buy + rows)
  src/game/gear_logic_generated.h  tier counts + per-tier WEAR and
                                   effect params (bank-11 camp/burn/
                                   shave logic)
  src/game/gear_names_generated.h  HERO-tab material names (bank-15
                                   gear overlay)

Table rows are indexed [tier - 1] (tiers are dense 1..N per slot;
tier 0 is the legacy flat bit, never a table row).  Types stay in
uint8 range: prices and usage rates above 255 fail loudly here instead of
silently truncating in ROM.

Usage:
    python3 tools/screen_compiler/gear_compile.py --all -o src/game/
    python3 tools/screen_compiler/gear_compile.py --all --check
    python3 tools/screen_compiler/gear_compile.py --self-test
"""
import argparse
import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent
GEAR_DIR = REPO_ROOT / "gear"

SLOT_ORDER = ("boots", "umbrella", "lantern")

# Per-slot tier parameter schema: field -> (kind, lo, hi).
# kind "u8": plain uint8; "shift": 1..7 shift count (0xFF = none; 0
# would shave 100% of steps and zero the journey).
SLOT_SCHEMAS = {
    "boots": {
        "shave_a": ("shift", 1, 7),
        "shave_b": ("shift_opt", 1, 7),
    },
    "umbrella": {
        "tax_div": ("enum", (0, 2)),
        "hunt": ("enum", (0, 1)),
    },
    "lantern": {
        "blowout": ("enum", (0, 1)),
        "cushion": ("u8", 0, 255),
    },
}


def _fail(errors, msg):
    errors.append(msg)
    return None


def load_slot(slot, errors):
    """Load and validate one gear/<slot>.json.  Returns the doc or None."""
    path = GEAR_DIR / (slot + ".json")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _fail(errors, "%s: file missing" % path)
    except json.JSONDecodeError as exc:
        return _fail(errors, "%s: invalid JSON (%s)" % (path, exc))
    if not isinstance(doc, dict):
        return _fail(errors, "%s: top level must be an object" % path)
    if doc.get("slot") != slot:
        _fail(errors, "%s: slot field must be %r" % (path, slot))
    before = len(errors)
    _validate_doc(slot, doc, errors)
    if len(errors) != before:
        for i in range(before, len(errors)):
            errors[i] = "%s: %s" % (path, errors[i])
        return None
    return doc


def load_all(errors):
    """Load and validate every slot.  Returns {slot: doc} (None on error)."""
    docs = {}
    ok = True
    for slot in SLOT_ORDER:
        doc = load_slot(slot, errors)
        if doc is None:
            ok = False
        else:
            docs[slot] = doc
    return docs if ok else None


def _c_list(values):
    return "{%s}" % ", ".join(str(v) for v in values)


def _shift_or_ff(v):
    return "0xFF" if v is None else str(v)


def build_tiers(docs):
    """gear_tiers_generated.h: tier counts only (no data).

    Single definition point for GEAR_*_TIERS: the shop/logic/names
    headers include this instead of defining the counts themselves,
    so a new tier cannot desync one reader.  No static data, so every
    bank can include it at zero ROM cost."""
    lines = [
        "/* GENERATED from the gear JSON files by tools/screen_compiler/gear_compile.py -- do not hand-edit.",
        " * Tier counts per slot (tiers are dense 1..N; tier 0 is the",
        " * legacy flat bit, never a table row).  Included by the",
        " * per-bank gear headers; define nothing else here. */",
        "#ifndef GEAR_TIERS_GENERATED_H",
        "#define GEAR_TIERS_GENERATED_H",
        "",
    ]
    for slot in SLOT_ORDER:
        n = len(docs[slot]["tiers"])
        lines.append("/* %s: %s */" % (slot, ", ".join(
            t["id"] for t in docs[slot]["tiers"])))
        lines.append("#define GEAR_%s_TIERS %d" % (slot.upper(), n))
        lines.append("")
    lines.append("#endif /* GEAR_TIERS_GENERATED_H */")
    lines.append("")
    return "\n".join(lines)


def build_names(docs):
    """gear_names_generated.h: HERO-tab material names (bank 15).

    One 8-byte NUL-padded record per tier (7 name cells + pad), slots
    back to back in SLOT_ORDER; the HERO value field draws the record
    at cols 9-15 (NULs render as blanks) with durability at 17-19.
    Bases are cumulative (8 * preceding tier counts), so a tier
    reorder, addition or rename flows through from gear/*.json with no
    hand-maintained copy.  Ids are validated to <= 7 chars (above), so
    every record's name cells are non-blank by construction."""
    bases = {}
    off = 0
    for slot in SLOT_ORDER:
        bases[slot] = off
        off += 8 * len(docs[slot]["tiers"])
    lines = [
        "/* GENERATED from the gear JSON files by tools/screen_compiler/gear_compile.py -- do not hand-edit.",
        " * HERO-tab material names for the bank-15 gear overlay.",
        " * Included once (its own ROM copy); shop/logic tables live in",
        " * their own banks (banks cannot share ROM data). */",
        "#ifndef GEAR_NAMES_GENERATED_H",
        "#define GEAR_NAMES_GENERATED_H",
        "",
        '#include "gear_tiers_generated.h"',
        "",
        "#include <stdint.h>",
        "",
    ]
    for slot in SLOT_ORDER:
        tiers = docs[slot]["tiers"]
        lines.append("/* %s: %s */" % (slot, ", ".join(
            t["id"] for t in tiers)))
    lines.append("static const char GEAR_NAMES_BLOB[] =")
    recs = [(t["id"] + "\0" * 8)[:8]
            for slot in SLOT_ORDER for t in docs[slot]["tiers"]]
    lines.append("    %s;" % " ".join('"%s"' % "".join(
        "\\0" if c == "\0" else c for c in rec)
        for rec in recs))
    for slot in SLOT_ORDER:
        lines.append("#define GEAR_NAMES_%s %uu" % (slot.upper(), bases[slot]))
    lines.append("")
    lines.append("#endif /* GEAR_NAMES_GENERATED_H */")
    lines.append("")
    return "\n".join(lines)


def build_shop(docs):
    """gear_shop_generated.h: tier counts + per-tier prices (bank 8)."""
    lines = [
        "/* GENERATED from the gear JSON files by tools/screen_compiler/gear_compile.py -- do not hand-edit.",
        " * Tier counts + per-tier prices for the bank-8 supply shop.",
        " * Included once (its own ROM copy); bank 11 reads the logic tables instead. */",
        "#ifndef GEAR_SHOP_GENERATED_H",
        "#define GEAR_SHOP_GENERATED_H",
        "",
        '#include "gear_tiers_generated.h"',
        "",
        "#include <stdint.h>",
        "",
    ]
    for slot in SLOT_ORDER:
        tiers = docs[slot]["tiers"]
        up = slot.upper()
        lines.append("/* %s: %s */" % (slot, ", ".join(
            "%s %dG" % (t["id"], t["price"]) for t in tiers)))
        lines.append("static const uint8_t GEAR_%s_PRICE[%d] = %s;" % (
            up, len(tiers), _c_list(t["price"] for t in tiers)))
        lines.append("")
    lines.append("#endif /* GEAR_SHOP_GENERATED_H */")
    lines.append("")
    return "\n".join(lines)


def build_logic(docs):
    """gear_logic_generated.h: tier counts + usage + effect params (bank 11)."""
    lines = [
        "/* GENERATED from the gear JSON files by tools/screen_compiler/gear_compile.py -- do not hand-edit.",
        " * Tier counts + per-tier usage and effect params for the bank-11 travel logic.",
        " * Included once (its own ROM copy); bank 8 reads the shop tables instead. */",
        "#ifndef GEAR_LOGIC_GENERATED_H",
        "#define GEAR_LOGIC_GENERATED_H",
        "",
        '#include "gear_tiers_generated.h"',
        "",
        "#include <stdint.h>",
        "",
    ]
    for slot in SLOT_ORDER:
        tiers = docs[slot]["tiers"]
        up = slot.upper()
        n = len(tiers)
        lines.append("/* %s: %s */" % (slot, ", ".join(
            "%s usage %d" % (t["id"], t["usage_per_day"]) for t in tiers)))
        lines.append("static const uint8_t GEAR_%s_WEAR[%d] = %s;" % (
            up, n, _c_list(t["usage_per_day"] for t in tiers)))
        if slot == "boots":
            lines.append("static const uint8_t GEAR_BOOTS_SHAVE_A[%d] = %s;" % (
                n, _c_list(t["shave_a"] for t in tiers)))
            lines.append("static const uint8_t GEAR_BOOTS_SHAVE_B[%d] = %s;" % (
                n, _c_list(_shift_or_ff(t["shave_b"]) for t in tiers)))
        elif slot == "umbrella":
            lines.append("static const uint8_t GEAR_UMBRELLA_TAXDIV[%d] = %s;" % (
                n, _c_list(t["tax_div"] for t in tiers)))
            lines.append("static const uint8_t GEAR_UMBRELLA_HUNTMODE[%d] = %s;" % (
                n, _c_list(t["hunt"] for t in tiers)))
        elif slot == "lantern":
            lines.append("static const uint8_t GEAR_LANTERN_BLOWOUT[%d] = %s;" % (
                n, _c_list(t["blowout"] for t in tiers)))
            lines.append("static const uint8_t GEAR_LANTERN_CUSHION[%d] = %s;" % (
                n, _c_list(t["cushion"] for t in tiers)))
        lines.append("")
    lines.append("#endif /* GEAR_LOGIC_GENERATED_H */")
    lines.append("")
    return "\n".join(lines)


def self_test():
    """Compiler self-test: invalid docs must fail validation; the
    shipped gear/ must compile to the known tuning."""
    errors = []
    bad_dup = {"slot": "boots", "tiers": [
        {"id": "CLOTH", "name": "x", "price": 1, "usage_per_day": 1,
         "shave_a": 3, "shave_b": None},
        {"id": "CLOTH", "name": "y", "price": 1, "usage_per_day": 1,
         "shave_a": 3, "shave_b": None},
    ]}
    errs = []
    _validate_doc("boots", bad_dup, errs)
    assert any("duplicate" in e for e in errs), errs
    errs = []
    bad_price = {"slot": "boots", "tiers": [
        {"id": "CLOTH", "name": "x", "price": 500, "usage_per_day": 1,
         "shave_a": 3, "shave_b": None},
    ]}
    _validate_doc("boots", bad_price, errs)
    assert any("price" in e for e in errs), errs
    errs = []
    bad_tax = {"slot": "umbrella", "tiers": [
        {"id": "WOODEN", "name": "x", "price": 1, "usage_per_day": 1,
         "tax_div": 3, "hunt": 0},
    ]}
    _validate_doc("umbrella", bad_tax, errs)
    assert any("tax_div" in e for e in errs), errs
    errs = []
    bad_many = {"slot": "lantern", "tiers": [
        {"id": "T%d" % i, "name": "x", "price": 10, "usage_per_day": 1,
         "blowout": 0, "cushion": 1}
        for i in range(1, 5)
    ]}
    _validate_doc("lantern", bad_many, errs)
    assert any("at most 3" in e for e in errs), errs
    errs = []
    bad_shift0 = {"slot": "boots", "tiers": [
        {"id": "ALL", "name": "x", "price": 10, "usage_per_day": 1,
         "shave_a": 0, "shave_b": None},
    ]}
    _validate_doc("boots", bad_shift0, errs)
    assert any("shave_a" in e for e in errs), errs
    errs = []
    bad_shave100 = {"slot": "boots", "tiers": [
        {"id": "ALL", "name": "x", "price": 10, "usage_per_day": 1,
         "shave_a": 1, "shave_b": 1},
    ]}
    _validate_doc("boots", bad_shave100, errs)
    assert any("100%" in e for e in errs), errs
    errs = []
    bad_long = {"slot": "lantern", "tiers": [
        {"id": "TOOLONGNAME", "name": "x", "price": 10, "usage_per_day": 1,
         "blowout": 0, "cushion": 1},
    ]}
    _validate_doc("lantern", bad_long, errs)
    assert any("longer than 7" in e for e in errs), errs
    # Shipped tuning spot-checks (pins the compiler mapping, not values).
    docs = load_all(errors)
    assert docs is not None, errors
    shop = build_shop(docs)
    logic = build_logic(docs)
    tiers = build_tiers(docs)
    names = build_names(docs)
    assert "GEAR_BOOTS_PRICE[3] = {50, 80, 120}" in shop, shop
    assert "GEAR_LANTERN_BLOWOUT[2] = {1, 0}" in logic, logic
    assert '#include "gear_tiers_generated.h"' in shop, shop
    assert '#include "gear_tiers_generated.h"' in logic, logic
    assert "#define GEAR_BOOTS_TIERS 3" in tiers, tiers
    assert "#define GEAR_LANTERN_TIERS 2" in tiers, tiers
    assert "#define GEAR_NAMES_BOOTS 0u" in names, names
    assert "#define GEAR_NAMES_UMBRELLA 24u" in names, names
    assert "#define GEAR_NAMES_LANTERN 48u" in names, names
    assert "CLOTH\\0\\0\\0" in names, names
    assert "MITHRIL\\0" in names, names
    assert "OIL\\0\\0\\0\\0\\0" in names, names
    print("gear self-test OK")
    return 0


def _validate_doc(slot, doc, errors):
    """Validate one already-loaded doc (shared by load_slot/self-test)."""
    schema = SLOT_SCHEMAS[slot]
    tiers = doc.get("tiers")
    if not isinstance(tiers, list) or not tiers:
        errors.append("tiers must be a non-empty list")
        return
    if len(tiers) > 3:
        errors.append("tiers must have at most 3 entries (2-bit tier field)")
        return
    seen = set()
    for n, t in enumerate(tiers, start=1):
        where = "tier %d" % n
        tid = t.get("id") if isinstance(t, dict) else None
        if not isinstance(tid, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", tid):
            errors.append("%s: id must match [A-Z][A-Z0-9_]*" % where)
        elif tid in seen:
            errors.append("%s: duplicate id %r" % (where, tid))
        elif len(tid) > 7:
            # HERO tab value field fits 7 name cells (cols 9-15).
            errors.append("%s: id %r longer than 7 chars (HERO field)" % (where, tid))
        else:
            seen.add(tid)
        if not isinstance(t, dict):
            errors.append("%s: must be an object" % where)
            continue
        if not isinstance(t.get("name"), str) or not t.get("name"):
            errors.append("%s: name must be a non-empty string" % where)
        price = t.get("price")
        if not isinstance(price, int) or isinstance(price, bool) \
                or not (1 <= price <= 255):
            errors.append("%s: price must be an int 1..255" % where)
        usage = t.get("usage_per_day")
        if not isinstance(usage, int) or isinstance(usage, bool) \
                or not (0 <= usage <= 255):
            errors.append("%s: usage_per_day must be an int 0..255" % where)
        for field, (kind, *bounds) in schema.items():
            v = t.get(field)
            if kind == "shift_opt" and v is None:
                continue
            if not isinstance(v, int) or isinstance(v, bool):
                errors.append("%s: %s must be an int" % (where, field))
                continue
            if kind in ("u8", "shift", "shift_opt"):
                lo, hi = bounds
                if not (lo <= v <= hi):
                    errors.append("%s: %s must be %d..%d" % (where, field, lo, hi))
            elif kind in ("enum", "flag01"):
                allowed = bounds[0] if kind == "enum" else (0, 1)
                if v not in allowed:
                    errors.append("%s: %s must be one of %s"
                                  % (where, field, sorted(allowed)))
        if slot == "boots":
            sa = t.get("shave_a")
            sb = t.get("shave_b")
            if isinstance(sa, int) and not isinstance(sa, bool) and 1 <= sa <= 7:
                if sb is None or (isinstance(sb, int) and not isinstance(sb, bool) and 1 <= sb <= 7):
                    frac = (128 >> sa) + (0 if sb is None else (128 >> sb))
                    if frac >= 128:
                        errors.append("%s: combined boot shave reaches 100%%" % where)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compile gear JSON to C.")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("-o", "--output", default="src/game",
                        help="Output directory for gear_*_generated.h")
    parser.add_argument("--check", action="store_true",
                        help="Do not write; exit nonzero on drift")
    parser.add_argument("--self-test", action="store_true",
                        help="Validate the compiler against bad docs")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    errors = []
    docs = load_all(errors)
    if docs is None:
        for e in errors:
            print("ERROR: %s" % e, file=sys.stderr)
        return 1

    out = Path(args.output)
    if not str(out).endswith(".h"):
        tiers_p = out / "gear_tiers_generated.h"
        shop_p = out / "gear_shop_generated.h"
        logic_p = out / "gear_logic_generated.h"
        names_p = out / "gear_names_generated.h"
    else:
        tiers_p = out.parent / "gear_tiers_generated.h"
        shop_p = out.parent / "gear_shop_generated.h"
        logic_p = out.parent / "gear_logic_generated.h"
        names_p = out.parent / "gear_names_generated.h"
    tiers_text = build_tiers(docs)
    shop_text = build_shop(docs)
    logic_text = build_logic(docs)
    names_text = build_names(docs)
    if args.check:
        for p, text, label in ((tiers_p, tiers_text, "tiers"),
                               (shop_p, shop_text, "shop"),
                               (logic_p, logic_text, "logic"),
                               (names_p, names_text, "names")):
            try:
                committed = p.read_text(encoding="utf-8")
            except FileNotFoundError:
                committed = None
            if committed is None or committed.strip() != text.strip():
                print("DRIFT: fresh compile differs from %s" % p,
                      file=sys.stderr)
                return 1
        print("gear --check OK: generated headers match fresh output")
        return 0
    tiers_p.parent.mkdir(parents=True, exist_ok=True)
    tiers_p.write_text(tiers_text, encoding="utf-8")
    shop_p.parent.mkdir(parents=True, exist_ok=True)
    shop_p.write_text(shop_text, encoding="utf-8")
    logic_p.write_text(logic_text, encoding="utf-8")
    names_p.write_text(names_text, encoding="utf-8")
    print("Wrote %s, %s, %s and %s" % (tiers_p, shop_p, logic_p, names_p))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
