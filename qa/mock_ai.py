"""Local stand-in for the AI provider: the mode in /tmp/ba_qa/mock_mode decides the answer."""
import json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
GOOD = {'choices': [{'message': {'content': json.dumps({'summary': 'بطارية ضعيفة <script>alert(77)</script>', 'severity': 'caution', 'severity_reason': 'r <img src=x onerror=alert(78)>',
  'follow_up_questions': ['q'], 'causes': [{'name': 'بطارية', 'likelihood': 'high', 'reasoning': 'x', 'checks': ['c'], 'zone': 'other'}],
  'suggested_items': [{'kind': 'part', 'description': 'بطارية <b>جديدة</b>', 'quantity': 1}]}, ensure_ascii=False)}}],
        'usage': {'prompt_tokens': 10, 'completion_tokens': 10}, 'model': 'mock'}
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        mode = open('/tmp/ba_qa/mock_mode').read().strip()
        open('/tmp/ba_qa/mock_hits', 'a').write(mode + '\n')
        if mode == 'slow': time.sleep(200)
        code, body = {'401': (401, b'{"error":{"message":"bad key sk-123"}}'), '429': (429, b'{"error":{"message":"rate"}}'),
                      '500': (500, b'<html>Internal</html>'), 'garbage': (200, b'not json at all'),
                      'badshape': (200, b'{"choices":[{"message":{"content":"{\\"x\\":1}"}}]}'),
                      'good': (200, json.dumps(GOOD).encode())}.get(mode, (200, json.dumps(GOOD).encode()))
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
ThreadingHTTPServer(('127.0.0.1', 8799), H).serve_forever()
