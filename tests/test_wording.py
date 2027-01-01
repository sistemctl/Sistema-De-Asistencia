"""Vocabulario: revisa los textos visibles de pantallas, mensajes, reportes y correos, y avisa si vuelve una palabra descartada.

Uso: venv/bin/python tests/test_wording.py            (con --ver escribe todos los textos, para leerlos seguidos)
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Palabra descartada → la que se usa
GLOSSARY = {
    r"biométricos?\b": "terminal biométrica",
    r"\bequipos?\b": "terminal",
    r"\bdispositivos?\b": "terminal",
    r"\blector(es)?\b": "terminal",
    r"\bmarcas\b|\b(la|una|última|cada|alguna|ninguna|otra|única|primera) marca\b": "marcación",
    r"\bcolaborador(es)?\b|\bpersonas?\b": "empleado",
    r"\bsin marcar\b": "sin marcación",
    r"\bfaltas\b": "ausencias",
    r"\bmin(utos)? tarde\b|\bentrada tarde\b|\bllegadas? tard(e|ía)s?\b": "tardanza",
    r"\bregresa\b|\bretorno\b": "regreso de almuerzo",
    r"\bcarnés?\b|\bcódigos? QR\b": "credencial QR",
    r"\blecturas? rechazadas?\b": "marcación observada",
    r"\bbackup\b|\bpunches\b|\bauth\b|\bsuccess": "en español",
    r"[\U0001F300-\U0001FAFF⚠⚡ℹ]": "sin emojis",
}
# Textos correctos aunque contengan una de esas palabras
ALLOWED = ("El dispositivo de esa dirección no es una terminal", "no configurada en .env", "¿Cambiar el código QR?", "Cambiar el código QR")


def js_texts(source):
    """Textos de un archivo JavaScript: cadenas y partes fijas de las plantillas, sin el código que llevan dentro."""
    found, i, stack, last = [], 0, [], ""
    while i < len(source):
        c, two = source[i], source[i:i + 2]
        if two == "//":
            i = source.find("\n", i) if "\n" in source[i:] else len(source)
        elif two == "/*":
            i = source.find("*/", i) + 2
        elif c == "/" and last in "(,=:[!&|?{};+>" or c == "/" and not last:
            match = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\])*\]|[^/\\\n])+/").match(source, i)
            i, last = (match.end(), "/") if match else (i + 1, c)
        elif c in "'\"":
            end = re.compile(r"(?:\\.|[^\\" + c + r"])*").match(source, i + 1).end()
            found.append((source.count("\n", 0, i) + 1, source[i + 1:end]))
            i, last = end + 1, c
        elif c == "`" or (c == "}" and stack and stack[-1] == 0):
            if c == "}":
                stack.pop()
            start, i = i + 1, i + 1
            while i < len(source) and source[i] != "`" and source[i:i + 2] != "${":
                i += 2 if source[i] == "\\" else 1
            found.append((source.count("\n", 0, start) + 1, source[start:i]))
            if source[i:i + 2] == "${":
                stack.append(0)
                i, last = i + 2, "{"
            else:
                i, last = i + 1, "`"
        else:
            if stack and c in "{}":
                stack[-1] += 1 if c == "{" else -1
            last = c if not c.isspace() else last
            i += 1
    return found


def py_texts(source):
    tree, hidden = ast.parse(source), set()
    for node in ast.walk(tree):
        doc = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        log = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", "") in ("logger", "logging")
        if doc or log:
            hidden.update(id(n) for n in ast.walk(node))
    return [(n.lineno, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in hidden]


def visible(text):
    """Quita etiquetas y código; deja lo que se lee, incluidas las ayudas y los nombres para lectores de pantalla."""
    text = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    labels = re.findall(r'(?:title|aria-label|placeholder|alt)="([^"]*)"?', text)
    plain = re.sub(r"^[^<>]*=\"[^<>]*>|<[^>]*>|<[^>]*$", " ", text)
    return [re.sub(r"\s+", " ", t).strip() for t in [plain, *labels]]


def is_code(text):
    """Nombres internos: identificadores, rutas, estilos y campos."""
    return not re.search(r"[a-záéíóúñ]", text, re.I) or bool(re.fullmatch(r"[\w./#?=&%:;,()\[\]{}$*+@|\\-]+", text) and (text.islower() and not re.fullmatch(r"[a-záéíóúñ]+", text) or re.search(r"[_/.=(#-]|[a-z][A-Z]", text)))


texts = []
for path in sorted([*ROOT.glob("frontend/*.html"), *ROOT.glob("frontend/js/*.js"), *ROOT.glob("backend/**/*.py")]):
    source, name = path.read_text(), str(path.relative_to(ROOT))
    parts = [(1, source)] if path.suffix == ".html" else js_texts(source) if path.suffix == ".js" else py_texts(source)
    texts += [(name, line, t) for line, part in parts for t in visible(part) if t and not is_code(t)]

if "--ver" in sys.argv:
    for name, line, text in texts:
        if re.search(r"[A-ZÁÉÍÓÚ¿¡]|[áéíóúñ]| ", text):
            print(f"{name.split('/')[-1]}:{line}: {text}")
    sys.exit()

fails = 0
ONE_WORD = {"device", "marca", "backup", "auth", "success", "punches"}  # claves que comparten nombre con una palabra
for name, line, text in texts:
    if text in ONE_WORD or any(a in text for a in ALLOWED):
        continue
    for bad, good in GLOSSARY.items():
        match = re.search(bad, text, re.I)
        if match:
            fails += 1
            print(f"FALLA {name}:{line} «{match.group()}» → {good}: {text[:150]}")
print(f"{'ok' if len(texts) > 1500 else 'FALLA'} se revisaron {len(texts)} textos")
print("FALLAS:", fails + (len(texts) <= 1500))
sys.exit(bool(fails) or len(texts) <= 1500)
