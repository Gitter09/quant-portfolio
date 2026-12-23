import gzip
import os
from tempfile import gettempdir
from hmac import compare_digest
from io import BytesIO

from flask import Flask, Request, abort, request
from werkzeug.exceptions import HTTPException

from app.routes import bp

if os.environ.get('VERCEL'):
    import yfinance as yf
    yf.set_tz_cache_location(os.path.join(gettempdir(), 'workbench-yfinance'))


class WorkbenchRequest(Request):
    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        return BytesIO()


def create_app(token):
    if not token or not token.strip():
        raise RuntimeError('Missing service token')
    app = Flask(__name__, static_folder=None)
    app.request_class = WorkbenchRequest
    app.config.update(MAX_CONTENT_LENGTH=5 * 1024 * 1024, MAX_FORM_PARTS=4)
    expected = ('Bearer ' + token).encode()

    @app.before_request
    def authenticate():
        if not compare_digest(request.headers.get('Authorization', '').encode(), expected):
            abort(401)
        if request.is_json:
            request.max_content_length = 256 * 1024

    @app.errorhandler(HTTPException)
    def http_error(exc):
        response = exc.get_response()
        response.set_data(app.json.dumps({'error': exc.name, 'fields': {}}))
        response.mimetype = 'application/json'
        return response

    @app.after_request
    def no_store(response):
        response.headers['Cache-Control'] = 'no-store'
        if response.is_json and response.content_length and response.content_length >= 4096:
            response.vary.add('Accept-Encoding')
            if request.accept_encodings['gzip'] > 0:
                response.set_data(gzip.compress(response.get_data(), compresslevel=1))
                response.headers['Content-Encoding'] = 'gzip'
        return response

    app.register_blueprint(bp, url_prefix='/api/workbench')
    return app


app = create_app(os.environ.get('WORKBENCH_TOKEN'))
