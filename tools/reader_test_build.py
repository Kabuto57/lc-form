"""READER TEST BUILDER: writes a one-page PDF that checks which page tricks the free Adobe Acrobat Reader allows.

    python reader_test_build.py              -> Reader-Test.pdf next to this script
    python reader_test_build.py some/path.pdf

Python standard library only (3.9+), no pikepdf, so it runs on a machine that cannot install anything: open this file on
github.com, click Raw, copy the text into a file called reader_test_build.py, run it with python.
Open the PDF in Acrobat Reader (JavaScript on), click "Run all tests". Each test is tried on its own and reported OK or
BLOCKED (error name: message). The result is shown in an alert and in the RESULT box on the page (select and copy it).
Tests 1-11 mirror what build_all.py's menu and QR code pages do (acrobat_js.py lcSpawnExtra, README items 33, 34, 47, 49).
Test 11 deletes the original page when the viewer allows it, so it runs last and the test page may then be gone.
The streams are not compressed, so the PDF is readable as text.
"""
import os
import sys

JS = r"""
var d = this, r = [], n0 = d.numPages;
function t(name, f) { try { r.push("OK       " + name + (f() || "")); } catch (e) { r.push("BLOCKED  " + name + "  (" + e.name + ": " + e.message + ")"); } }
function pg() { return "  (pages now " + d.numPages + ")"; }
function spawn() { d.getTemplate("TPL").spawn({nPage: d.numPages, bRename: true, bOverlay: false}); }
function del() { if (d.numPages <= n0) throw new Error("no spawned page to delete"); d.deletePages(d.numPages - 1); }
function show() { var s = r.join("\n"); try { d.getField("RESULT").value = s; } catch (e) {} return s; }
r.push("Viewer: " + app.viewerType + " " + app.viewerVersion + " (" + app.viewerVariation + ")");
r.push("Pages at start: " + n0);
t("1 hide/show a field", function () { var f = d.getField("T1"); f.display = display.hidden; f.display = display.visible; });
t("2 reset a field", function () { d.getField("T1").value = "x"; d.resetForm(["T1"]); });
t("3 switch a layer off/on", function () { var o = d.getOCGs(); o[0].state = false; o[0].state = true; return "  (" + o.length + " layer)"; });
t("4 Template.spawn a copy at the end", function () { spawn(); return pg(); });
t("5 deletePages of that copy", function () { del(); return pg(); });
t("6 spawnPageFromTemplate (older way)", function () { d.spawnPageFromTemplate("TPL", d.numPages, true, false); return pg(); });
t("7 deletePages of that copy", function () { del(); return pg(); });
t("8 spawn again after a delete", function () { spawn(); return pg(); });
t("9 delete that one too", function () { del(); return pg(); });
t("10 template.hidden false/true (old show/hide)", function () { var p = d.getTemplate("TPL"); p.hidden = false; p.hidden = true; });
r.push("Pages after tests 1-10 (started with " + n0 + "): " + d.numPages);
show();
t("11 delete an original page (the second one)", function () { spawn(); d.deletePages(1); d.deletePages(d.numPages - 1); return pg(); });
r.push("Final page count: " + d.numPages);
var s = show();
app.alert(s, 3);
"""


def esc(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def txt(s, y, size=11):
    return "BT /F1 %d Tf 50 %d Td (%s) Tj ET\n" % (size, y, esc(s))


def build():
    main = (txt("Reader test", 790, 18)
            + txt("1. Make sure JavaScript is on. 2. Click the red button. 3. Select the text in the big box,", 765)
            + txt("copy it (Ctrl+C) and send it to the developer. The same text also pops up in a message box.", 750)
            + "/OC /L1 BDC\n" + txt("This line is on a layer (test 3 switches it off and on).", 715) + "EMC\n"
            + txt("Field for tests 1 and 2:", 675))
    tpl = txt("TEMPLATE PAGE (TPL): a copy of a hidden page, made by the test.", 790, 14)
    objs = {
        1: "<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [8 0 R 9 0 R 10 0 R 13 0 R] /DR << /Font << /Helv 7 0 R >> >> "
           "/DA (/Helv 0 Tf 0 g) /NeedAppearances true >> /Names << /Templates << /Names [(TPL) 11 0 R] >> >> "
           "/OCProperties << /OCGs [6 0 R] /D << /ON [6 0 R] /Order [6 0 R] >> >> >>",
        2: "<< /Type /Pages /Kids [3 0 R 14 0 R] /Count 2 >>",
        3: "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Annots [8 0 R 9 0 R 10 0 R] "
           "/Resources << /Font << /F1 5 0 R >> /Properties << /L1 6 0 R >> >> >>",
        4: ("stream", main),
        5: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        6: "<< /Type /OCG /Name (Test layer) >>",
        7: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        8: "<< /Type /Annot /Subtype /Widget /FT /Btn /Ff 65536 /T (RUN) /Rect [50 600 250 640] /F 4 /P 3 0 R "
           "/MK << /BG [0.78 0.06 0.18] /CA (Run all tests) >> /DA (/Helv 12 Tf 1 g) "
           "/A << /S /JavaScript /JS (%s) >> >>" % esc(JS),
        9: "<< /Type /Annot /Subtype /Widget /FT /Tx /T (T1) /Rect [200 665 400 685] /F 4 /P 3 0 R "
           "/DA (/Helv 10 Tf 0 g) /MK << /BC [0 0 0] >> >>",
        10: "<< /Type /Annot /Subtype /Widget /FT /Tx /Ff 4097 /T (RESULT) /Rect [50 60 545 580] /F 4 /P 3 0 R "
            "/V () /DA (/Helv 9 Tf 0 g) /MK << /BC [0 0 0] /BG [0.95 0.95 0.95] >> >>",
        # the hidden template: a page that is in /Names /Templates and NOT in the /Pages tree
        11: "<< /Type /Template /MediaBox [0 0 595 842] /Contents 12 0 R /Annots [13 0 R] "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
        12: ("stream", tpl),
        14: "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 15 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        15: ("stream", txt("Test page: test 11 deletes this page.", 790, 14)),
        13: "<< /Type /Annot /Subtype /Widget /FT /Tx /T (TF1) /Rect [50 700 250 720] /F 4 /P 11 0 R "
            "/DA (/Helv 10 Tf 0 g) /MK << /BC [0 0 0] >> >>",
    }
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offs = {}
    for n in sorted(objs):
        offs[n] = len(out)
        o = objs[n]
        if isinstance(o, tuple):
            o = "<< /Length %d >>\nstream\n%s\nendstream" % (len(o[1].encode("latin-1")), o[1])
        out += ("%d 0 obj\n%s\nendobj\n" % (n, o)).encode("latin-1")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    for n in sorted(objs):
        out += ("%010d 00000 n \n" % offs[n]).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)).encode()
    return bytes(out)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "Reader-Test.pdf")
    data = build()
    with open(path, "wb") as f:
        f.write(data)
    print("Wrote %s (%d bytes)" % (path, len(data)))


if __name__ == "__main__":
    main()
