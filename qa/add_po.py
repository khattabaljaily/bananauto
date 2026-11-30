"""add_po(dict) appends English texts for new msgids (skips existing ones)."""
import sys
PO = '/home/khattab/LocalServer/banan/projects/bananauto/locale/en/LC_MESSAGES/django.po'
def add(new):
    s = open(PO, encoding='utf-8').read()
    for k, v in new.items():
        key = k.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
        val = v.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
        if f'\nmsgid "{key}"\n' not in s:
            flag = '#, python-format\n' if ('%(' in k or '%s' in k) else ''
            s += f'\n{flag}msgid "{key}"\nmsgstr "{val}"\n'
    open(PO, 'w', encoding='utf-8').write(s)
