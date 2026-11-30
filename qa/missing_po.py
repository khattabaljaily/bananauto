"""List msgids that have no English text (runs makemessages on a throw-away copy)."""
import os, re, shutil, subprocess, sys, tempfile
root = '/home/khattab/LocalServer/banan/projects/bananauto'
tmp = tempfile.mkdtemp()
for d in ('apps', 'templates', 'locale', 'PROJECT'):
    shutil.copytree(os.path.join(root, d), os.path.join(tmp, d), ignore=shutil.ignore_patterns('__pycache__'))
subprocess.run([root + '/.venv/bin/django-admin', 'makemessages', '-l', 'en'], cwd=tmp, check=True, capture_output=True)
text = open(tmp + '/locale/en/LC_MESSAGES/django.po', encoding='utf-8').read()
shutil.rmtree(tmp)
for block in text.split('\n\n'):
    block = '\n'.join(l for l in block.split('\n') if not l.startswith('#|'))
    if block.startswith('#~') or 'msgid' not in block:
        continue
    fuzzy = re.search(r'^#,.*fuzzy', block, re.M)
    ids = re.search(r'msgid (.*?)\nmsgstr', block, re.S) or re.search(r'msgid (.*?)\nmsgid_plural', block, re.S)
    strs = re.findall(r'^msgstr(?:\[\d\])? (.*?)(?=\nmsgstr|\Z)', block, re.S | re.M)
    join = lambda s: ''.join(re.findall(r'"(.*)"', s))
    if ids and join(ids.group(1)) and (fuzzy or any(not join(s) for s in strs)):
        print(join(ids.group(1)))
