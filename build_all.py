"""BUILD ALL: one PDF with a main menu and every trade form, like the old smart form.

    python build_all.py          -> out/Trade-Application-Forms.pdf

Builds each form file (the same way as build.py), then joins them into one PDF:
  - the main menu page (Import / Export / Loans / Guarantees) with a tick box for the Bank's terms (TERMS_TEXT).
    Click a form's name to open it; if the box is not ticked an alert asks the user to tick it first.
  - each form, as built on its own (questions, rules, Check form / Reset form, QR code page), plus a
    "Main menu" button on every page (except the extra QR code pages, which have no buttons).
  - bookmarks for every form.
The PDF opens with ONLY the menu page. Every form's pages are hidden page templates ("LC_0", "LC_1" ..., and "LC_qrx" for the
extra QR code page), in /Names /Templates, so the form's fields keep their names ("LC.applicant_name").
Clicking a form on the menu (or its bookmark) runs openForm (document script "00 menu"): if the tick box (field "ACCEPT") is off it
asks to tick it; else it removes any form pages still there (menuCleanup), copies the form's templates in right after the menu
with Template.spawn (bRename false; or the older spawnPageFromTemplate) and goes to the form's first page.
The "Main menu" button on every form page (not the extra QR code pages) and the Main menu bookmark ask "Going back to the main menu
will clear all your answers on this form. Continue?"; Yes clears that form (resetForm), sets a flag (lcAllowClean) and goes to page 0;
they delete no page. Page 0's Page Open action runs menuCleanup only when that flag is set (Page Open also fires on scrolling,
zoom, bookmarks and reopening a saved file, which must not wipe a form): it deletes every page after page 0 (last first, each in
try/catch) and resets the forms that had pages. openForm asks first if leftover pages of another form have answers.
A box with widgets on a template and on a spawned page may give an array for .page: lcPageOf gives the spawned page number, and every
script reads .page through it. Generate QR Code with more than 2 codes spawns that form's "LC_qrx" right after its QR code page and
removes it with deletePages. Needs JavaScript on for the buttons and checks.
Each form keeps its own rules and QR code: Check form, Reset form, Generate QR Code and Print Form work on that form
only (its fields are renamed "LC.applicant_name", "BG.applicant_name" ..., and its scripts are made to match).
Needs the form files below (in forms/) and the engine files in this folder. No terms and conditions pages: the old form has them
but every one of its scripts keeps them hidden, so users never saw them.
"""
import io
import json
import warnings
import os
import re
import sys
import zlib

import pikepdf
from pikepdf import Array, Dictionary, Name, String

from build import check_form, load_form
from layout import ACCENT, FORMATS, MARGIN, PAGE_HEIGHT, PAGE_WIDTH, fmt, pdf_string, safe, width, wrap
from pdf_writer import build

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out", "Trade-Application-Forms.pdf")

# The menu, as the old smart form grouped it: (group, [(form file, code used in field names)]).
MENU = [
    ("Import", [("lc_form.py", "LC"), ("lc_amendment_form.py", "LCA")]),
    ("Export", [("eblc_form.py", "EBLC"), ("bill_of_exchange_eblc_form.py", "BEEBLC"),
                ("obc_form.py", "OBC"), ("bill_of_exchange_obc_form.py", "BEOBC"),
                ("bill_of_exchange_form.py", "BE")]),
    ("Loans", [("import_financing_form.py", "DBRP"), ("export_financing_form.py", "EXP")]),
    ("Guarantees", [("bg_form.py", "BG"), ("sblc_form.py", "SBLC"),
                    ("bg_amendment_form.py", "BGA"), ("sblc_amendment_form.py", "SBLCA")]),
]
# The wording beside the tick box on the menu page (change it here).
TERMS_TEXT = "I have read and agree to the Bank's terms and conditions for trade applications."
W, H, M = PAGE_WIDTH, PAGE_HEIGHT, MARGIN
FUNCTIONS = ("lcRules", "lcDates", "lcPayload", "lcQrMatrix", "lcDrawQr", "lcWords", "lcModel", "lcDeps", "lcState",
             "lcBytes", "lcCodes", "lcExtra", "lcSlot", "lcPagesFor", "lcLastPage", "lcQrCheck")   # functions and the rules engine's variables


# ==================================================================================================================
# ONE FORM'S SCRIPTS, MADE TO WORK BESIDE THE OTHERS
# ==================================================================================================================
def scoped(js, code, before_qr):
    """A form's JavaScript, rewritten for the joined PDF: its fields are "CODE.name", its functions "lcRules_CODE"
    ..., Reset form clears only this form, and Print Form prints only this form's pages. Every form's pages are always in
    the PDF, so a form's first page is not fixed (the extra QR code pages of the forms before it push it down): it is found
    when the button is pressed, as the form's QR code page minus before_qr (the number of pages in front of that page in
    the form)."""
    # a field with a widget on a hidden template AND on a spawned page may give an array (or -1) for .page: lcPageOf (document
    # script "00 menu") gives the spawned page number. Every read of a box's .page goes through it.
    js = re.sub(r"\b((?:d|this)\.getField\(\"__qr\"\))\.page\b", r"lcPageOf(\1)", js)
    js = re.sub(r"\b(qrBox|field)\.page\b", r"lcPageOf(\1)", js)
    js = js.replace("getField(", 'getField("%s." + ' % code)
    js = js.replace("n = d.getNthFieldName(i);", 'n = d.getNthFieldName(i); if (n.indexOf("%s.") != 0) continue; n = n.slice(%d);' % (code, len(code) + 1))
    js = re.sub(r"\b(%s)\b" % "|".join(FUNCTIONS), lambda m: m.group(1) + "_" + code, js)
    js = js.replace("this.print(true, 0, ", 'this.print(true, lcPageOf(this.getField("%s.__qr")) - %d, ' % (code, before_qr))   # from this form's first page
    # an extra QR code page: this form's template, put right after the QR code page and the extra pages already there, not at
    # the end of the PDF (bOverlay false inserts the new page BEFORE page nPage). lcSpawnExtra has both ways of copying it.
    call = 'lcSpawnExtra(d, "qrx", d.numPages)'
    assert call in js or "lcSpawnExtra" not in js, "scoped(): the extra QR page call changed"
    js = js.replace(call, 'lcSpawnExtra(d, "%s_qrx", lcPageOf(d.getField("%s.__qr")) + pages.length + 1)' % (code, code))
    js = js.replace("this.resetForm();", 'this.resetForm(["%s"]);' % code)
    # The hidden __checks calculation (one per form, 13 in all) runs only for this form: when the box that changed is this
    # form's (an incremental check), or, when no box is named (a full check), only while the page on screen is one of this
    # form's pages (its first page up to its last QR code page, extra pages included; never the menu page). Otherwise all 13
    # forms would do a full check at every open, reset and save. The form's own buttons run their full check themselves.
    here = ('(function (d) { var q = lcPageOf(d.getField("%(c)s.__qr")), p = d.pageNum; return q >= 1 && p >= q - %(n)d && '
            '(p <= q || (p <= q + 7 && p <= q + lcExtra_%(c)s(d).length)); })(this)') % {"c": code, "n": before_qr}   # (7 = most extra pages)
    js = js.replace("/*calc*/", 'if (event.source ? String(event.source.name).indexOf("%s.") == 0 : %s) ' % (code, here))
    return js


def rewrite_scripts(pdf, code, before_qr):
    """Every script in one form's PDF (document script, field events, button actions), scoped to the form. Scripts
    sit in actions (dictionaries with /JS), which can be objects of their own or inside other dictionaries."""
    seen = set()

    def visit(obj):
        if isinstance(obj, (Dictionary, pikepdf.Stream)):
            if obj.is_indirect:
                if obj.objgen in seen:
                    return
                seen.add(obj.objgen)
            if isinstance(obj, Dictionary) and Name.JS in obj:
                js = obj.JS
                text = js.read_bytes().decode("latin-1") if isinstance(js, pikepdf.Stream) else str(js)
                new = scoped(text, code, before_qr)
                obj.JS = pdf.make_stream(zlib.compress(new.encode("latin-1")), Filter=Name.FlateDecode) if isinstance(js, pikepdf.Stream) else String(new)
            for key in list(obj.keys()):
                if key not in ("/Parent", "/P", "/Kids") or key == "/Kids":
                    visit(obj[key])
        elif isinstance(obj, Array):
            for item in obj:
                visit(item)

    visit(pdf.Root)
    for page in pdf.pages:
        visit(page.obj)


# ==================================================================================================================
# PAGES OF OUR OWN: THE MENU
# ==================================================================================================================
def text_op(s, x, y, size, bold=False, colour=(0, 0, 0)):
    return "BT /%s %s Tf %s rg %s %s Td (%s) Tj ET" % ("F2" if bold else "F1", fmt(size), " ".join(fmt(c) for c in colour),
                                                    fmt(x), fmt(y), pdf_string(safe(s)))


def new_page(out, ops):
    helv = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=Name.WinAnsiEncoding)
    bold = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name("/Helvetica-Bold"), Encoding=Name.WinAnsiEncoding)
    page = pikepdf.Page(Dictionary(Type=Name.Page, MediaBox=[0, 0, W, H],
                                   Resources=Dictionary(Font=Dictionary(F1=out.make_indirect(helv), F2=out.make_indirect(bold))),
                                   Contents=out.make_stream(zlib.compress(" ".join(ops).encode("cp1252", "replace")), Filter=Name.FlateDecode)))
    out.pages.append(page)
    return out.pages[-1]


def header(title):
    """The same header as the forms: issuer, a rule, the page title."""
    return [text_op("DEMO BANK · TRADE SERVICES", M, H - 28, 9, True), "0 G 0.8 w %s %s m %s %s l S" % (fmt(M), fmt(H - 34), fmt(W - M), fmt(H - 34)),
            text_op(title, M, H - 58, 15, True)]


def link(page, rect, action):
    annots = page.obj.get(Name.Annots) or Array()
    annots.append(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=rect, Border=[0, 0, 0], A=action))
    page.obj.Annots = annots


def show(code):
    """The action that goes to one form (openForm is in the document script "00 menu")."""
    return Dictionary(S=Name.JavaScript, JS=String('openForm(this, "%s");' % code))


def back(code):
    """The action of a form page's Main menu button (menuBack is in the document script "00 menu")."""
    return Dictionary(S=Name.JavaScript, JS=String('menuBack(this, "%s");' % code))


def tick_box(out, page, rect):
    """The terms tick box (field "ACCEPT"): black outline, white, a tick when on; off = /Off, on = /Yes."""
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    box = "1 g 0 0 %s %s re f 0 G 0.75 w 0.375 0.375 %s %s re S " % (fmt(w), fmt(h), fmt(w - 0.75), fmt(h - 0.75))
    zapf = out.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.ZapfDingbats))

    def ap(body):
        return out.make_stream(body.encode("latin-1"), Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, w, h],
                               Resources=Dictionary(Font=Dictionary(ZaDb=zapf)))
    on, off = ap(box + "q 0 g BT /ZaDb %s Tf %s %s Td (4) Tj ET Q" % (fmt(h * 0.8), fmt(w * 0.15), fmt(h * 0.22))), ap(box)
    field = out.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Widget, FT=Name.Btn, T=String("ACCEPT"), TU=String(TERMS_TEXT), V=Name.Off, AS=Name.Off,
        Rect=rect, F=4, P=page.obj, DA=String("/ZaDb 0 Tf 0 g"), MK=Dictionary(CA=String("4")),
        AP=Dictionary(N=Dictionary(Yes=on, Off=off), D=Dictionary(Yes=on, Off=off))))
    annots = page.obj.get(Name.Annots) or Array()
    annots.append(field)
    page.obj.Annots = annots
    return field


# The document script "00 menu". The PDF opens with only the menu page (page 0). Every form's pages are hidden page templates
# CODE_0, CODE_1 ... (and CODE_qrx, the extra QR code page). openForm (a click on the menu or a bookmark) checks the terms tick
# box (field "ACCEPT"), removes any form pages still there (menuCleanup), then copies the form's templates in right after the
# menu with Template.spawn (bRename false: the fields keep their names, "LC.applicant_name") and goes to the first. The Main
# menu button (menuBack, also the Main menu bookmark) asks, clears that form's answers (resetForm), sets lcAllowClean (the time) and goes to
# page 0; it deletes no page itself. Page 0's Page Open action (menuPageOpen) runs menuCleanup only within 5 s of that and while the form has no answers (Page
# Open also fires on scrolling up, zoom, a bookmark, reopening a saved file, and must not delete a form then): it deletes every
# page after page 0, last first, and resets the forms whose pages were there (a field's value stays when its page is deleted,
# because the template still has a widget). openForm cleans leftover pages itself, asking first if that form has answers.
# lcPageOf: a box with widgets on a template and on a spawned page may give an array or -1 for .page; this gives the
# spawned page's number (-1 if none). The forms' scripts use it (see scoped). Nothing here calls app.alert except openForm / menuBack.
MENU_JS = """var PAGES = __PAGES__;
var TITLES = __TITLES__;
function lcPageOf(f) {
  var p = f ? f.page : -1, best = -1, i;
  if (typeof p == "number") return p;
  if (p && typeof p.length == "number") {
    for (i = 0; i < p.length; i++) if (typeof p[i] == "number" && p[i] > best) best = p[i];
  }
  return best;
}
function menuSpawn(d, name, nPage) {
  var template = null, firstError = null;
  try {
    template = d.getTemplate ? d.getTemplate(name) : null;
    if (template) { template.spawn({nPage: nPage, bRename: false, bOverlay: false}); return; }
  } catch (e) { firstError = e; }
  try {
    if (typeof d.spawnPageFromTemplate == "function") { d.spawnPageFromTemplate(name, nPage, false, false); return; }
  } catch (e2) { firstError = e2; }
  throw new Error("could not add the page " + name + (firstError ? " (" + firstError + ")" : ""));
}
var lcAllowClean = 0;   // only menuGoBack sets it (to the time, in ms): the page 0 Page Open action deletes the form's pages only within 5 s of it
var MENU_BUSY = false;      // a cleanup is running (a delete inside it can fire Page Open again)
function menuOpenCode(d) {   // the code of the form whose pages are in the PDF now ("" if none)
  for (var c in PAGES) {
    try { if (lcPageOf(d.getField(c + ".__qr")) >= 1) return c; } catch (e) {}
  }
  return "";
}
function menuHasAnswers(d, code) {   // has this form any answer different from its start value?
  for (var i = 0; i < d.numFields; i++) {
    var n = d.getNthFieldName(i);
    if (n.indexOf(code + ".") != 0 || n.indexOf("__") >= 0) continue;
    try {
      var f = d.getField(n);
      if (f && f.type != "button" && String(f.value) != String(f.defaultValue)) return true;
    } catch (e) {}
  }
  return false;
}
function menuCleanup(d) {   // never alerts; returns the number of pages left after the menu
  if (MENU_BUSY) return d.numPages - 1;
  MENU_BUSY = true;
  var calculateWas = d.calculate;
  try {
    var codes = [], c, i;
    for (c in PAGES) {
      try { if (lcPageOf(d.getField(c + ".__qr")) >= 1) codes.push(c); } catch (e) {}
    }
    for (i = d.numPages - 1; i >= 1; i--) {
      try { d.deletePages(i); } catch (e) {}
    }
    d.calculate = false;
    try { if (codes.length) d.resetForm(codes); } catch (e) {}
  } finally {
    d.calculate = calculateWas;
    MENU_BUSY = false;
  }
  return d.numPages - 1;
}
function menuPageOpen(d) {   // the menu page's Page Open action: it also fires on scrolling, zoom, the bookmark, reopening
  var t = lcAllowClean;
  lcAllowClean = 0;
  if (!t || new Date().getTime() - t > 5000) return;   // no Yes just now (a stuck flag is too old to count)
  var was = menuOpenCode(d);
  if (was != "" && menuHasAnswers(d, was)) return;      // after a real Yes the form was just cleared: answers mean the person came back to it
  menuCleanup(d);
}
function openForm(d, code) {
  var step = "start";
  try {
    lcAllowClean = 0;
    if (d.getField("ACCEPT").value == "Off") {
      app.alert("Please tick the box to agree to the Bank's terms and conditions.", 3);
      return;
    }
    if (d.numPages > 1) {
      var was = menuOpenCode(d);
      if (was != "" && menuHasAnswers(d, was) &&
          app.alert("Opening a form will clear all your answers on " + TITLES[was] + ". Continue?", 2, 2) != 4) return;
      if (menuCleanup(d) > 0) {
        app.alert("The PDF viewer could not remove the pages of the form that was open before, so no other form can be opened. Please close this PDF without saving, then open it again.", 1);
        return;
      }
    }
    for (var k = 0; k < PAGES[code]; k++) {
      step = "add page " + (k + 1);
      menuSpawn(d, code + "_" + k, 1 + k);
    }
    step = "go to the form";
    d.pageNum = 1;
    try { d.calculateNow(); } catch (e) {}
  } catch (e) {
    app.alert("This PDF viewer would not open " + TITLES[code] + " (step " + step + ", " + e.name + ": " + e.message + "). Viewer: " +
              app.viewerType + " " + app.viewerVersion + ".", 1);
  }
}
function menuGoBack(d, code) {   // what runs after Yes: clear the form, allow the cleanup, go to page 0 (its Page Open deletes the pages)
  try { d.resetForm([code]); } catch (e) {}
  lcAllowClean = new Date().getTime();
  try { d.pageNum = 0; } catch (e) { lcAllowClean = 0; throw e; }
}
function menuBack(d, code) {
  if (app.alert("Going back to the main menu will clear all your answers on this form. Continue?", 2, 2) != 4) return;
  menuGoBack(d, code);
}
function menuBookmark(d) {   // the Main menu bookmark: with a form open it is the Main menu button, else just page 0
  var code = d.numPages > 1 ? menuOpenCode(d) : "";
  if (code != "") menuBack(d, code);
  else d.pageNum = 0;
}
"""


# ==================================================================================================================
# JOINING
# ==================================================================================================================
def main():
    warnings.filterwarnings("ignore", message="Copying pages")   # the fields are joined by hand below
    out = pikepdf.new()
    menu_page = new_page(out, [])
    entries, fields, recalcs, scripts, pages_of, qr_extra, form_pages = [], [], [], [], {}, {}, {}
    for group, forms in MENU:
        for file, code in forms:
            spec = load_form(file)   # from the forms folder
            assert spec.IN_MENU, f"{file} says IN_MENU = False: it must not be in MENU"
            check_form(spec.FORM, spec.DEFAULTS, FORMATS)
            src = pikepdf.open(io.BytesIO(build(spec.FORM, spec.DEFAULTS)))
            first = len(out.pages)
            last = first + len(src.pages) - 1
            qr = next(f for f in src.Root.AcroForm.Fields if str(f.T) == "__qr")
            before_qr = len(src.pages) - 1   # the QR code page is the form's last page (checked next)
            assert (qr.get("/P") or qr.Kids[0].P).objgen == src.pages[-1].objgen, f"{code}: the QR code page is not the last page"
            rewrite_scripts(src, code, before_qr)
            # the form's fields go under one parent field named after the form ("BG" -> "BG.applicant_name")
            parent = src.make_indirect(Dictionary(T=String(code), Kids=Array()))
            for f in src.Root.AcroForm.Fields:
                f.Parent = parent
                parent.Kids.append(f)
            doc_js = src.make_indirect(src.Root.Names.JavaScript.Names[1])
            extra_page = src.Root.Names.Templates.Names[1]   # the extra QR code page (template "qrx"): not one of the form's pages
            calc = [f for f in src.Root.AcroForm.Fields if str(f.T) == "__checks"]
            out.pages.extend(src.pages)
            fields.append(out.copy_foreign(parent))
            recalcs += [out.copy_foreign(c) for c in calc]
            scripts.append((f"{len(scripts):02d} {code}", out.copy_foreign(doc_js)))
            for i in range(first, last + 1):   # a "Main menu" button beside Check form / Reset form
                page = out.pages[i]
                x = W - M - 3 * 68 + 4
                page.contents_add(out.make_stream(("q %s rg %s %s 64 13 re f Q " % (" ".join(map(fmt, ACCENT)), fmt(x), fmt(H - 25)) +
                                                   text_op("Main menu", x + (64 - width("Main menu", 8)) / 2, H - 21.5, 8, False, (1, 1, 1))).encode("cp1252")))
                if Name.F1 not in page.Resources.Font:
                    page.Resources.Font.F1 = out.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=Name.WinAnsiEncoding))
                for a in page.obj.Annots:   # spawn drops GoTo links (README 35b): "< Previous page" / "Next page >" become pageNum -= 1 / += 1
                    if a.get(Name.Subtype) == Name.Link and a.get(Name.A, {}).get(Name.S) == Name.GoTo:
                        gap = [p.objgen for p in out.pages[first:last + 1]].index(a.A.D[0].objgen) - (i - first)
                        a.A = Dictionary(S=Name.JavaScript, JS=String("this.pageNum %s= %d;" % ("+" if gap > 0 else "-", abs(gap))))
                link(page, [x, H - 25, x + 64, H - 12], back(code))
            title = spec.FORM["title"]
            entries.append((group, title, re.search(r"[A-Z]+-\d+", spec.FORM["formCode"]).group(0), code))
            pages_of[code] = (first, before_qr)
            form_pages[code] = [out.pages[i].obj for i in range(first, last + 1)]
            qr_extra[code] = out.copy_foreign(extra_page)   # the same copy the fields' widgets point to (see the assert at the end)

    # the menu page
    ops = header("Trade Application Forms") + [text_op("Please select the form that you require. Every form is kept in this PDF after this page, with its own answers; Main menu brings you back here.", M, H - 76, 9)]
    terms = wrap(TERMS_TEXT, 9, W - 2 * M - 24)
    for k, ln in enumerate(terms):
        ops.append(text_op(ln, M + 24, H - 98 - k * 11, 9))
    box_rect = [M, H - 100, M + 12, H - 88]
    y, links = H - 128 - 11 * (len(terms) - 1), []
    for group in [g for g, _ in MENU]:
        ops.append(text_op(group, M, y, 12, True))
        y -= 18
        for g, title, form_code, code in entries:
            if g != group:
                continue
            lines = wrap(title, 9.5, W - 2 * M - 18 - 130)
            for k, ln in enumerate(lines):
                ops.append(text_op(ln, M + 18, y - k * 11.5, 9.5))
            ops.append(text_op(f"Form {form_code}", W - M - width(f"Form {form_code}", 8), y, 8, False, (0.35, 0.35, 0.35)))
            links.append(([M + 14, y - 4 - 11.5 * (len(lines) - 1), W - M, y + 11], code))
            y -= 17 + 11.5 * (len(lines) - 1)
        y -= 10
    ops.append(text_op("Open this PDF in Adobe Acrobat or Reader with JavaScript on: the forms are checked, and a click here goes to a form, only with JavaScript.", M, 50, 8, False, (0.35, 0.35, 0.35)))
    menu_page.obj.Contents = out.make_stream(zlib.compress(" ".join(ops).encode("cp1252", "replace")), Filter=Name.FlateDecode)
    menu_page.obj.Resources = Dictionary(Font=Dictionary(
        F1=out.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=Name.WinAnsiEncoding)),
        F2=out.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name("/Helvetica-Bold"), Encoding=Name.WinAnsiEncoding))))
    for rect, code in links:
        link(menu_page, rect, show(code))
    menu_page.obj.AA = Dictionary(O=Dictionary(S=Name.JavaScript, JS=String("try { menuPageOpen(this); } catch (e) {}")))   # Page Open
    accept = tick_box(out, menu_page, box_rect)
    assert y > 70, "menu text runs into the footer"

    # each form's extra QR code page is a hidden page template ("LC_qrx"): Generate QR Code copies it in only when needed
    # and so is every form page ("LC_0", "LC_1" ...): taken out of the page tree, so the PDF opens with the menu page only
    templates = Array()
    named = [(f"{code}_qrx", page) for code, page in qr_extra.items()]
    named += [(f"{code}_{k}", page) for code, pages in form_pages.items() for k, page in enumerate(pages)]
    del out.pages[1:]
    for pages in form_pages.values():
        for p in pages:
            del p.Parent
            p.Type = Name.Template   # a hidden template's page is /Type /Template
    for name, page in sorted(named):
        templates.append(String(name))   # a name tree: names in sorted order
        templates.append(page)

    # one AcroForm for all, every form's document script, bookmarks
    dr = Dictionary(Font=Dictionary(
        Helv=out.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=Name.WinAnsiEncoding)),
        ZaDb=out.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.ZapfDingbats))))
    dr.Font.Helvetica = dr.Font.Helv
    out.Root.AcroForm = out.make_indirect(Dictionary(Fields=Array(fields + [accept]), DR=dr, DA=String("/Helv 0 Tf 0 g"), CO=Array(recalcs)))
    scripts.append(("00 menu", out.make_indirect(Dictionary(S=Name.JavaScript, JS=String(
        MENU_JS.replace("__PAGES__", json.dumps({c: n + 1 for c, (_, n) in pages_of.items()}))
        .replace("__TITLES__", json.dumps({c: t for _, t, _, c in entries})))))))
    names = Array()
    for name, action in sorted(scripts):
        names.append(String(name))
        names.append(action)
    out.Root.Names = Dictionary(JavaScript=Dictionary(Names=names), Templates=Dictionary(Names=templates))
    with out.open_outline() as o:
        o.root.append(pikepdf.OutlineItem("Main menu", action=Dictionary(S=Name.JavaScript, JS=String("menuBookmark(this);"))))
        for group, title, form_code, code in entries:
            o.root.append(pikepdf.OutlineItem(title, action=show(code)))
    out.docinfo[Name.Title] = String("Trade Application Forms")
    out.Root.PageMode = Name.UseOutlines
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    out.save(OUT, deterministic_id=True)
    check = pikepdf.open(OUT)
    problems = check.check_pdf_syntax()
    assert not problems, problems
    tops = [str(f.T) for f in check.Root.AcroForm.Fields]
    assert len(tops) == len(set(tops)) == len(entries) + 1 and "ACCEPT" in tops and "OPEN" not in tops, tops
    assert len(check.pages) == 1, "only the menu page may be in the page tree"
    assert len(check.Root.Names.Templates.Names) == 2 * (len(entries) + sum(before + 1 for _, before in pages_of.values())), "a form's page templates are missing"
    names = {str(n): p for n, p in zip(*[iter(check.Root.Names.Templates.Names)] * 2)}
    for code, (_, before) in pages_of.items():   # every form page is a template, in order, and the widgets point at it
        for k in range(before + 1):
            assert names[f"{code}_{k}"].Type == Name.Template and Name.Parent not in names[f"{code}_{k}"], f"{code}_{k}"
        qr = next(f for f in next(f for f in check.Root.AcroForm.Fields if str(f.T) == code).Kids if str(f.T) == "__qr")
        assert qr.Kids[0].P.objgen == names[f"{code}_{before}"].objgen, f"{code}: the QR code box is not on its last template"
    assert "menuPageOpen" in str(check.pages[0].obj.AA.O.JS), "the menu's Page Open action is missing"
    for tname, tpage in names.items():   # no GoTo link may be left on a template page (spawned copies lose them): all JavaScript
        for a in tpage.get(Name.Annots, []):
            if a.get(Name.Subtype) == Name.Link:
                assert a.A.S == Name.JavaScript, f"{tname}: a GoTo link is left"
    bookmark = [str(i.action.JS) for i in check.open_outline().root if i.title == "Main menu"]
    assert bookmark == ["menuBookmark(this);"], "the Main menu bookmark must be a script"
    for entry in entries:   # each form's extra QR code page is its template, and its QR rows sit on that very page
        code = entry[3]
        row = next(f for f in check.Root.AcroForm.Fields if str(f.T) == code).Kids
        row = next(k for k in row if str(k.T) == "__qrx_1_5").Kids[0]
        assert row.P.objgen == names[f"{code}_qrx"].objgen, f"{code}: extra QR rows are not on the template"
    assert Name.Pages not in check.Root.Names
    js = next(str(x.JS) for n, x in zip(*[iter(check.Root.Names.JavaScript.Names)] * 2) if str(n) == "00 menu")
    assert "__PAGES__" not in js and "__TITLES__" not in js and "function menuCleanup" in js and "function lcPageOf" in js
    pageopen = js[js.index("function menuPageOpen"):js.index("function openForm")]
    assert ("var t = lcAllowClean;\n  lcAllowClean = 0;\n  if (!t || new Date().getTime() - t > 5000) return;" in pageopen
            and "menuHasAnswers(d, was)) return;" in pageopen and pageopen.index("lcAllowClean = 0") < pageopen.index("menuCleanup(d)")
            and "setTimeOut" not in js), "Page Open must clear the flag first, ignore an old flag (5 s) and a form with answers"
    assert js.count("lcAllowClean = new Date().getTime()") == 1 and "lcAllowClean = new Date().getTime();\n  try { d.pageNum = 0;" in js, "only menuGoBack may set the flag (a time), just before pageNum = 0"
    assert "if (MENU_BUSY) return" in js, "menuCleanup has no re-entrancy guard"
    assert any(str(a.get("/T")) == "ACCEPT" for a in check.pages[0].obj.Annots), "tick box missing"
    print(f"Wrote out/Trade-Application-Forms.pdf: menu page + {len(entries)} forms "
          f"({sum(n + 1 for _, n in pages_of.values())} form pages, all hidden page templates)")


if __name__ == "__main__":
    main()
