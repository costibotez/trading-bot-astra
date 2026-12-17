"""Authorized deployment visitors can read published results only."""
from http.server import BaseHTTPRequestHandler
import os
import re
from urllib.parse import parse_qs, urlparse
import psycopg


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url=urlparse(self.path)
        filename=parse_qs(url.query).get('asset',[url.path.lstrip('/')])[0]
        if not re.fullmatch(r'[a-z0-9-]{1,55}\.(csv|json)',filename):
            self.send_error(404)
            return
        try:
            with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=7,autocommit=True) as db:
                result=db.execute('SELECT payload FROM astra_publications WHERE name=%s',(filename,)).fetchone()
        except Exception as err:
            print('Publication unavailable:',type(err).__name__)
            self.send_error(503)
            return
        if not result:
            self.send_error(404)
            return
        body=result[0]
        self.send_response(200)
        if filename.endswith('.csv'):
            self.send_header('Content-Type','text/csv; charset=utf-8')
            self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        else:
            self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Encoding','gzip')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','private, no-store')
        self.end_headers()
        self.wfile.write(body)
