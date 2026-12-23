import math
import re
from datetime import date

import numpy as np
from curl_cffi.requests.exceptions import Timeout as CurlTimeout
from requests.exceptions import Timeout as RequestsTimeout
from yfinance.exceptions import YFRateLimitError


class Failure(Exception):
    def __init__(self, message, field=None, status=422):
        super().__init__(message)
        self.fields = {field: message} if field else {}
        self.status = status


TIMEOUTS = (TimeoutError, CurlTimeout, RequestsTimeout)


def provider(call, *args, nullable=False, **kwargs):
    try:
        data = call(*args, **kwargs)
    except TIMEOUTS as exc:
        raise Failure('Market provider timed out', status=504) from exc
    except YFRateLimitError as exc:
        raise Failure('Market provider rate limit reached', status=429) from exc
    except Exception as exc:
        if getattr(getattr(exc, 'response', None), 'status_code', None) == 429:
            raise Failure('Market provider rate limit reached', status=429) from exc
        raise Failure('Market provider unavailable', status=502) from exc
    if data is None and not nullable:
        raise Failure('Market provider returned no usable data', status=502)
    return data


def only(data, *fields):
    if not isinstance(data, dict):
        raise Failure('Expected an object')
    extra = data.keys() - set(fields)
    if extra:
        error = Failure('Unexpected fields')
        error.fields = dict.fromkeys(sorted(extra), 'Unexpected field')
        raise error


def number(data, field, default=None, *, low=None, high=None, integer=False):
    value = data.get(field)
    if value is None or value == '':
        value = default
    try:
        if isinstance(value, bool):
            raise ValueError
        result = float(value)
        if (not math.isfinite(result) or abs(result) > 1e18 or
                (integer and not result.is_integer()) or
                (low is not None and result < low) or (high is not None and result > high)):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise Failure('Invalid numeric value', field) from None
    return int(result) if integer else result


def text(data, field, default=None, *, limit=100, choices=None):
    value = data.get(field, default)
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise Failure('Invalid text value', field)
    value = value.strip()
    if choices is not None and value not in choices:
        raise Failure('Unsupported value', field)
    return value


def symbol(data, field='ticker'):
    value = text(data, field, limit=25).upper()
    if not re.fullmatch(r'[A-Z0-9^][A-Z0-9.^=\-]{0,24}', value):
        raise Failure('Invalid ticker', field)
    return value


def symbols(data, field):
    value = data.get(field)
    if isinstance(value, str):
        value = value.split(',')
    if not isinstance(value, list) or not 1 <= len(value) <= 15:
        raise Failure('Provide 1–15 tickers', field)
    result = [symbol({field: item}, field) for item in value]
    if len(set(result)) != len(result):
        raise Failure('Duplicate ticker', field)
    return result


CURRENCIES = {'$': 'USD', '₹': 'INR', '€': 'EUR', '£': 'GBP', '¥': None}


def currency_code(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value in CURRENCIES:
        return CURRENCIES[value]
    return value if re.fullmatch(r'[A-Z]{3}|GBp|ZAc|ILA', value) else None


def currency(data, default='USD'):
    result = currency_code(text(data, 'currency', default, limit=8))
    if not result:
        raise Failure('Use a currency code such as USD, INR or EUR', 'currency')
    return result


def clean(value):
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [clean(item) for item in value]
    if isinstance(value, np.generic):
        return clean(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, date):
        return value.isoformat()
    return value


def response(data, source='market', as_of=None, currency=None):
    return dict(data=clean(data), source=source, asOf=as_of, currency=currency)


def chart(title, *traces, **layout):
    return {'data': list(traces), 'layout': {'title': title, **layout}}


def line(x, y, name, **kwargs):
    return dict(type='scatter', mode='lines', x=x, y=y, name=name, **kwargs)


def dates(index):
    return index.strftime('%Y-%m-%d').tolist()
