from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status = status
        self.code = code
        self.message = message


def missing():
    return ApiError(404, "RESOURCE_NOT_FOUND", "找不到该资源")


def error_response(request, status, code, message):
    request.state.error_code = code
    return JSONResponse({"code": code, "message": message, "requestId": request.state.request_id}, status)


def request_id():
    return str(uuid4())


def database(request: Request):
    with request.app.state.database.session() as session:
        yield session


def check_origin(request: Request):
    origin = request.headers.get("origin")
    if origin != request.app.state.settings.app_origin:
        raise ApiError(403, "ORIGIN_NOT_ALLOWED", "请在 PlaySpark 页面操作")
