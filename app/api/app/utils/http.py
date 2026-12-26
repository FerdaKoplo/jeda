from flask import request


def parse_json_object(error_cls: type[Exception] = ValueError) -> dict:
    payload = request.get_json(silent=True)
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise error_cls("JSON object body is required.")
    return payload
