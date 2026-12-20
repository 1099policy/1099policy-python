from __future__ import absolute_import, division, print_function

import functools
import hmac
import io
import json
import logging
import sys
import os
import re

import ten99policy
import six
from six.moves.urllib.parse import parse_qsl


TEN99POLICY_LOG = os.environ.get("TEN99POLICY_LOG")

logger = logging.getLogger("ten99policy")

__all__ = [
    "io",
    "parse_qsl",
    "utf8",
    "log_info",
    "log_debug",
    "logfmt",
]


def utf8(value):
    if six.PY2 and isinstance(value, six.text_type):
        return value.encode("utf-8")
    else:
        return value


def is_appengine_dev():
    return "APPENGINE_RUNTIME" in os.environ and "Dev" in os.environ.get(
        "SERVER_SOFTWARE", ""
    )


def _console_log_level():
    if ten99policy.log in ["debug", "info"]:
        return ten99policy.log
    elif TEN99POLICY_LOG in ["debug", "info"]:
        return TEN99POLICY_LOG
    else:
        return None


def log_debug(message, **params):
    msg = logfmt(dict(message=message, **params))
    if _console_log_level() == "debug":
        print(msg, file=sys.stderr)
    logger.debug(msg)


def log_info(message, **params):
    msg = logfmt(dict(message=message, **params))
    if _console_log_level() in ["debug", "info"]:
        print(msg, file=sys.stderr)
    logger.info(msg)


# Fields whose values never go to the console log, even with log = 'debug'
# (Notion #519). A key matches if it contains one of these, case ignored, so
# "webhook_secret" and "access_token" are masked too.
SENSITIVE_KEY_PARTS = ("tax_identification", "secret", "token", "password")
REDACTED = "[REDACTED]"

# `key: value` / `key=value` pairs inside free text: a body that is not JSON,
# a dict the API sent back as a string, a query string. The key pattern only
# starts where a key can start (not in the middle of a word) and the value is
# matched separately, so masking stays linear in the length of the text: an
# earlier single pattern backtracked quadratically on long runs of word
# characters, and 30 KB of them took over ten seconds.
_KEY_CHARS = r"[\w.\-\[\]]"
_PAIR_KEY_RE = re.compile(
    r"""(?<!%s)['"]?(?P<name>%s+)['"]?\s*[:=]\s*""" % (_KEY_CHARS, _KEY_CHARS)
)
_PAIR_VALUE_RE = re.compile(r"""'[^']*'|"[^"]*"|[^\s,;&}\]]+""")


def _is_sensitive_key(key):
    key = six.text_type(key).lower()
    return any(part in key for part in SENSITIVE_KEY_PARTS)


def _mask_text(text):
    out = []
    pos = 0
    while True:
        key = _PAIR_KEY_RE.search(text, pos)
        if key is None:
            break
        out.append(text[pos : key.end()])
        pos = key.end()
        if not _is_sensitive_key(key.group("name")):
            # Carry on right after the separator, so a sensitive pair in
            # this value ("note=password=x") is still found.
            continue
        value = _PAIR_VALUE_RE.match(text, pos)
        if value is None:
            continue
        quote = value.group()[0] if value.group()[:1] in ("'", '"') else ""
        out.append(quote + REDACTED + quote)
        pos = value.end()
    out.append(text[pos:])
    return "".join(out)


def debug_bodies_logged():
    """Whether a log_debug line would go anywhere: the console or a handler.

    Masking a body costs a JSON parse and a walk over every string in it, so
    callers only build the masked copy when it will be logged.
    """
    return _console_log_level() == "debug" or logger.isEnabledFor(logging.DEBUG)


def redact(value):
    """Copy of `value` (dicts, lists, strings) with sensitive fields masked."""
    if isinstance(value, dict):
        return dict(
            (k, REDACTED if _is_sensitive_key(k) and v is not None else redact(v))
            for k, v in six.iteritems(value)
        )
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, six.string_types):
        return _mask_text(value)
    return value


def redact_for_log(body):
    """A request or response body as a string that is safe to log."""
    if body is None:
        return None
    if isinstance(body, (bytes, bytearray)):
        body = body.decode("utf-8", "replace")
    if isinstance(body, (dict, list, tuple)):
        return json.dumps(redact(body), default=six.text_type)
    if not isinstance(body, six.string_types):
        # A streamed response: reading it here would consume it.
        return "(streamed body, not logged)"
    try:
        data = json.loads(body)
    except ValueError:
        return _mask_text(body)
    return json.dumps(redact(data))


def _test_or_live_environment():
    if ten99policy.api_key is None:
        return
    match = re.match(r"sk_(live|test)_", ten99policy.api_key)
    if match is None:
        return
    return match.groups()[0]


def logfmt(props):
    def fmt(key, val):
        # Handle case where val is a bytes or bytesarray
        if six.PY3 and hasattr(val, "decode"):
            val = val.decode("utf-8")
        # Check if val is already a string to avoid re-encoding into
        # ascii. Since the code is sent through 2to3, we can't just
        # use unicode(val, encoding='utf8') since it will be
        # translated incorrectly.
        if not isinstance(val, six.string_types):
            val = six.text_type(val)
        if re.search(r"\s", val):
            val = repr(val)
        # key should already be a string
        if re.search(r"\s", key):
            key = repr(key)
        return "{key}={val}".format(key=key, val=val)

    return " ".join([fmt(key, val) for key, val in sorted(props.items())])


# Borrowed from Django's source code
if hasattr(hmac, "compare_digest"):
    # Prefer the stdlib implementation, when available.
    def secure_compare(val1, val2):
        return hmac.compare_digest(utf8(val1), utf8(val2))

else:

    def secure_compare(val1, val2):
        """
        Returns True if the two strings are equal, False otherwise.
        The time taken is independent of the number of characters that match.
        For the sake of simplicity, this function executes in constant time
        only when the two strings have the same length. It short-circuits when
        they have different lengths.
        """
        val1, val2 = utf8(val1), utf8(val2)
        if len(val1) != len(val2):
            return False
        result = 0
        if six.PY3 and isinstance(val1, bytes) and isinstance(val2, bytes):
            for x, y in zip(val1, val2):
                result |= x ^ y
        else:
            for x, y in zip(val1, val2):
                result |= ord(x) ^ ord(y)
        return result == 0


def get_object_classes():
    # This is here to avoid a circular dependency
    from ten99policy.object_classes import OBJECT_CLASSES

    return OBJECT_CLASSES


def convert_to_ten99policy_object(
    resp, api_key=None, ten99policy_version=None, ten99policy_environment=None
):
    # If we get a Ten99PolicyResponse, we'll want to return a
    # Ten99PolicyObject with the last_response field filled out with
    # the raw API response information
    ten99policy_response = None

    if isinstance(resp, ten99policy.ten99policy_response.Ten99PolicyResponse):
        ten99policy_response = resp
        resp = ten99policy_response.data

    if isinstance(resp, list):
        return [
            convert_to_ten99policy_object(
                i, api_key, ten99policy_version, ten99policy_environment
            )
            for i in resp
        ]
    elif isinstance(resp, dict) and not isinstance(
        resp, ten99policy.ten99policy_object.Ten99PolicyObject
    ):
        resp = resp.copy()
        klass_name = resp.get("object")
        if isinstance(klass_name, six.string_types):
            klass = get_object_classes().get(
                klass_name, ten99policy.ten99policy_object.Ten99PolicyObject
            )
        else:
            klass = ten99policy.ten99policy_object.Ten99PolicyObject

        return klass.construct_from(
            resp,
            api_key,
            ten99policy_version=ten99policy_version,
            ten99policy_environment=ten99policy_environment,
            last_response=ten99policy_response,
        )
    else:
        return resp


def convert_to_dict(obj):
    """Converts a Ten99PolicyObject back to a regular dict.

    Nested Ten99PolicyObjects are also converted back to regular dicts.

    :param obj: The Ten99PolicyObject to convert.

    :returns: The Ten99PolicyObject as a dict.
    """
    if isinstance(obj, list):
        return [convert_to_dict(i) for i in obj]
    # This works by virtue of the fact that Ten99PolicyObjects _are_ dicts. The dict
    # comprehension returns a regular dict and recursively applies the
    # conversion to each value.
    elif isinstance(obj, dict):
        return {k: convert_to_dict(v) for k, v in six.iteritems(obj)}
    else:
        return obj


def populate_headers(idempotency_key):
    if idempotency_key is not None:
        return {"Ten99Policy-Idempotent-Key": idempotency_key}
    return None


def merge_dicts(x, y):
    z = x.copy()
    z.update(y)
    return z


class class_method_variant(object):
    def __init__(self, class_method_name):
        self.class_method_name = class_method_name

    def __call__(self, method):
        self.method = method
        return self

    def __get__(self, obj, objtype=None):
        @functools.wraps(self.method)
        def _wrapper(*args, **kwargs):
            if obj is not None:
                # Method was called as an instance method, e.g.
                # instance.method(...)
                return self.method(obj, *args, **kwargs)
            elif len(args) > 0 and isinstance(args[0], objtype):
                # Method was called as a class method with the instance as the
                # first argument, e.g. Class.method(instance, ...) which in
                # Python is the same thing as calling an instance method
                return self.method(args[0], *args[1:], **kwargs)
            else:
                # Method was called as a class method, e.g. Class.method(...)
                class_method = getattr(objtype, self.class_method_name)
                return class_method(*args, **kwargs)

        return _wrapper
