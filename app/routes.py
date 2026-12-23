from math import isfinite
from statistics import median

from flask import Blueprint, current_app, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from . import market, models, workbooks
from .inputs import Failure, currency, number, only, response, text

bp = Blueprint('workbench', __name__)
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def binary(stream, name):
    return send_file(stream, mimetype=XLSX, as_attachment=True, download_name=name)


def sample(data):
    only(data)
    return binary(workbooks.sample(), 'sample-lbo.xlsx')


def databook():
    if request.mimetype != 'multipart/form-data':
        raise Failure('Expected multipart data', 'databook', 415)
    values = request.form.to_dict()
    only(values, 'currency', 'units')
    uploads = request.files.getlist('databook')
    if set(request.files) != {'databook'} or len(uploads) != 1 or any(len(v)>1 for _,v in request.form.lists()):
        raise Failure('Upload exactly one databook workbook', 'databook')
    unit = currency(values)
    scale = {'absolute': 1, 'millions': 1e6, 'crore': 1e7}[text(values,'units','absolute',choices=('absolute','millions','crore'))]
    data = workbooks.databook(uploads[0], scale)
    display_scale = 1e7 if unit == 'INR' else 1e6
    data['manual_inputs'] = dict(currency=unit, manual_ebitda=data['ebitda']/display_scale,
                                 manual_net_debt=data['net_debt']/display_scale)
    data['provenance'] = {'ebitda':'databook','total_debt':'databook','cash':'databook','net_debt':'databook'}
    return response(data, 'manual', currency=unit)


def comparable_export(data, result):
    if 'target' not in data and 'peers' not in data:
        return None
    raw_peers = data.get('peers')
    if not isinstance(raw_peers, list) or not 1 <= len(raw_peers) <= 15:
        raise Failure('Expected 1–15 comparable companies', 'peers')
    unit = currency(data)

    def parse(raw, target=False):
        only(raw, 'ticker', 'price', 'market_cap', 'net_debt', 'ebitda', 'ev', 'shares',
             'currency', 'financial_currency', 'multiple', 'fx')
        if 'currency' in raw and currency(raw) != unit:
            raise Failure('All comparables must use the scenario currency', 'currency')
        item = {'ticker':text(raw, 'ticker', limit=60), 'net_debt':number(raw,'net_debt'),
                'ebitda':number(raw,'ebitda',low=1e-9)}
        if not item['ticker']:
            raise Failure('Company name is required', 'ticker')
        for key in ('price','market_cap'):
            item[key] = None if target and raw.get(key) is None else number(raw,key,low=0)
        item['ev'] = item['market_cap'] + item['net_debt'] if item['market_cap'] is not None else None
        return item

    target = parse(data.get('target'), target=True)
    peers = [parse(peer) for peer in raw_peers]
    names = [p['ticker'].upper() for p in (target,*peers)]
    if len(set(names)) != len(names):
        raise Failure('Company labels must be distinct', 'peers')
    if any(not 0 < p['ev']/p['ebitda'] < 150 for p in peers):
        raise Failure('Peer multiple outside usable range', 'peers')
    if abs(target['ebitda'] - result['assumptions']['target_ebitda']) > 1e-8 * target['ebitda']:
        raise Failure('Target EBITDA differs from the LBO assumption', 'target_ebitda')
    actual = median(p['ev']/p['ebitda'] for p in peers)
    if abs(actual - result['assumptions']['peer_median']) > 1e-8 * actual:
        raise Failure('Peer median differs from the comparable companies', 'peer_median')
    return target, peers


def reverse_lbo(data, export=False):
    unit = currency(data)
    result = models.lbo(data)
    comps = comparable_export(data,result)
    if export:
        return binary(workbooks.lbo_workbook(result, unit, comps), 'lbo.xlsx')
    return response(result,'illustrative' if result['mode']=='illustrative' else 'manual',currency=unit)


def dcf(data, export=False):
    result = models.dcf(data)
    if export:
        return binary(workbooks.dcf_workbook(result), 'dcf.xlsx')
    return response(result,'manual',currency=result['assumptions']['currency'])


OPERATIONS = {
    'search':market.search, 'comps':market.comps, 'databook':databook, 'sample-lbo':sample,
    'lbo':reverse_lbo, 'lbo.xlsx':lambda data: reverse_lbo(data, export=True),
    'valuation':market.valuation, 'dcf':dcf, 'dcf.xlsx':lambda data: dcf(data, export=True),
    'optimizer':market.optimizer, 'risk':market.risk, 'options':market.options,
    'surface':market.surface, 'pairs':market.pairs, 'credit':market.credit,
}


def run(operation):
    try:
        if operation == 'databook':
            result = databook()
        else:
            if not request.is_json:
                raise Failure('Expected JSON', status=415)
            data = request.get_json()
            if not isinstance(data, dict):
                raise Failure('Expected a JSON object')
            for field, value in data.items():
                pending = [value]
                while pending:
                    item = pending.pop()
                    if isinstance(item, float) and not isfinite(item):
                        raise Failure('Invalid numeric value', field)
                    if isinstance(item, dict):
                        pending.extend(item.values())
                    elif isinstance(item, list):
                        pending.extend(item)
            result = OPERATIONS[operation](data)
        return jsonify(result) if isinstance(result,dict) else result
    except Failure as exc:
        return jsonify(error=str(exc), fields=exc.fields), exc.status
    except HTTPException:
        raise
    except Exception as exc:
        current_app.logger.error('Workbench %s failed (%s)', operation, type(exc).__name__)
        return jsonify(error='Calculation failed', fields={}), 500


for operation in OPERATIONS:
    bp.add_url_rule('/'+operation, operation.replace('.', '_'), lambda operation=operation: run(operation),
                    methods=['POST'], provide_automatic_options=False)
