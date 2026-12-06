"""Reads assets/copyright.txt and writes it into installer.iss (#define MyCopyright) and version.txt (LegalCopyright)."""
import re
c = open("assets/copyright.txt", encoding="utf-8").read().strip()
assert '"' not in c and "'" not in c
p = "installer.iss"
s = open(p, encoding="utf-8-sig").read()
s = re.sub(r'#define MyCopyright "[^\n]*"', lambda m: '#define MyCopyright "%s"' % c, s)
open(p, "w", encoding="utf-8-sig").write(s)
p = "version.txt"
s = open(p, encoding="utf-8").read()
esc = "".join(ch if ord(ch) < 128 else "\\u%04x" % ord(ch) for ch in c)
s = re.sub(r"StringStruct\('LegalCopyright', '[^\n]*'\)", lambda m: "StringStruct('LegalCopyright', '%s')" % esc, s)
open(p, "w", encoding="utf-8").write(s)
print("copyright applied:", c)
