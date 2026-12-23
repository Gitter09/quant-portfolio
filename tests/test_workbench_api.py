import io
import math
import os
import unittest
from unittest.mock import PropertyMock, patch

from openpyxl import Workbook, load_workbook

with patch.dict(os.environ, {'WORKBENCH_TOKEN': 'local-fixture-only'}):
    from index import app


class WorkbenchFixture:
    def setUp(self):
        self.client = app.test_client()
        self.auth = {'Authorization': 'Bearer local-fixture-only'}

    def post(self, key, **data):
        return self.client.post('/api/workbench/' + key, headers=self.auth, json=data)


class WorkbenchTest(WorkbenchFixture, unittest.TestCase):
    def test_boundary(self):
        self.assertEqual(self.client.post('/api/workbench/lbo', json={}).status_code, 401)
        self.assertEqual(self.client.get('/tracking', headers=self.auth).status_code, 404)
        self.assertEqual(self.client.get('/api/workbench/lbo', headers=self.auth).status_code, 405)
        self.assertEqual(self.post('lbo', mode='explicit', unexpected=1).status_code, 422)
        self.assertEqual(self.post('risk', ticker='KO', value=math.inf, horizon=1).status_code, 422)

    def test_lbo_and_editable_workbook(self):
        inputs = dict(mode='explicit', target_ebitda=100, exit_ebitda=140, debt_paydown=200,
                      lbo_leverage=5, lbo_exit_mult=10, lbo_irr=20, lbo_years=5)
        for irr, leverage, paydown in [(20, 5, 200), (21, 5, 200), (20, 1, 200), (20, 5, 0)]:
            scenario = dict(inputs, lbo_irr=irr, lbo_leverage=leverage, debt_paydown=paydown)
            response = self.post('lbo', **scenario)
            self.assertEqual(response.status_code, 200, response.json)
            data = response.json['data']
            debt = leverage * 100
            equity = (1400 - max(0, debt - paydown)) / (1 + irr / 100)**5
            self.assertAlmostEqual(data['ev'], debt + equity)
            self.assertAlmostEqual(data['sponsor_equity'], equity)
            self.assertAlmostEqual(data['entry_multiple'], (debt + equity) / 100)
            self.assertAlmostEqual(data['sensitivity']['matrix'][2][3], debt + (1470-max(0,debt-paydown))/(1+irr/100)**5)
            binary = self.post('lbo.xlsx', **scenario)
            self.assertEqual(binary.status_code, 200)
            workbook = load_workbook(io.BytesIO(binary.data))
            self.assertTrue(any(cell.data_type == 'f' and 'MAX(0,' in cell.value for row in workbook.active for cell in row))
            cached = load_workbook(io.BytesIO(binary.data), data_only=True)
            self.assertAlmostEqual(cached.active['B14'].value, debt + equity)
        self.assertAlmostEqual(self.post('lbo', mode='comps', target_ebitda=100, peer_median=10).json['data']['ev'], 450+800/1.2**5)

    def test_comps_workbook_links_and_caches(self):
        peers = [dict(ticker='=1+1', price=10, market_cap=60, net_debt=20, ebitda=10),
                 dict(ticker='https://example.com', price=20, market_cap=100, net_debt=20, ebitda=10)]
        for cap in (700, None):
            target = dict(ticker='=2+2', market_cap=cap, net_debt=30, ebitda=100)
            inputs = dict(mode='comps', target_ebitda=100, peer_median=10, target=target, peers=peers)
            result = self.post('lbo', **inputs).json['data']
            response = self.post('lbo.xlsx', **inputs)
            self.assertEqual(response.status_code, 200, response.json)
            formulas = load_workbook(io.BytesIO(response.data))
            cached = load_workbook(io.BytesIO(response.data), data_only=True)
            table = formulas['Comps & Valuation']
            values = cached['Comps & Valuation']
            self.assertEqual(table['A5'].value, '=1+1')
            self.assertEqual(table['A5'].data_type, 's')
            self.assertIsNone(table['A6'].hyperlink)
            self.assertEqual(table['A8'].value, '=2+2 (Target)')
            self.assertEqual(table['A8'].data_type, 's')
            self.assertIn('C5+D5', table['F5'].value)
            self.assertIn('F6/E6', table['G6'].value)
            self.assertEqual(table['B13'].value, '=MEDIAN(G5:G6)')
            for cell, expected in dict(F5=80, G5=8, F6=120, G6=12, B13=10,
                                       B14=1000, B15=970, F8=730 if cap else None,
                                       G8=7.3 if cap else None).items():
                self.assertEqual(values[cell].value, expected)
            self.assertIn("'Comps & Valuation'!E8", formulas.active['B2'].value)
            self.assertIn("'Comps & Valuation'!B13", formulas.active['B10'].value)
            self.assertAlmostEqual(cached.active['B14'].value, result['ev'])
            for row, scenarios in enumerate(result['sensitivity']['matrix'], 18):
                for col, expected in enumerate(scenarios, 2):
                    self.assertEqual(formulas.active.cell(row, col).data_type, 'f')
                    self.assertAlmostEqual(cached.active.cell(row, col).value, expected)

    def test_both_dcf_methods_export(self):
        inputs = dict(currency='EUR', fcf=10, shares=10, current_price=8, net_debt=0,
                      ebitda=10, growth_rate=0, discount_rate=10, terminal_rate=0)
        self.assertAlmostEqual(self.post('dcf', **inputs).json['data']['intrinsic_value'], 10)
        self.assertEqual(self.post('dcf', **dict(inputs, terminal_rate=10)).status_code, 422)
        self.assertEqual(self.post('dcf', **dict(inputs, shares=0)).status_code, 422)
        for method, terminal, discount, price in [('growth', 0, .5, 8), ('multiple', 1, 10, 0)]:
            scenario = dict(inputs, method=method, terminal_rate=terminal, discount_rate=discount,
                            current_price=price, net_debt=3, growth_rate=2, ebitda=13, ticker='{=1+1}')
            result = self.post('dcf', **scenario).json['data']
            response = self.post('dcf.xlsx', **scenario)
            self.assertEqual(response.status_code, 200)
            sheet = load_workbook(io.BytesIO(response.data), data_only=True).active
            formulas = load_workbook(io.BytesIO(response.data)).active
            self.assertEqual(sheet['B1'].value, 'EUR')
            self.assertEqual(formulas['B2'].value, '{=1+1}')
            self.assertEqual(formulas['B2'].data_type, 's')
            self.assertAlmostEqual(sheet['B15'].value, result['intrinsic_value'])
            self.assertIn('B15/B11', formulas['B16'].value)
            if price:
                self.assertAlmostEqual(sheet['B16'].value * 100, result['upside'])
            else:
                self.assertIsNone(sheet['B16'].value)
            for row, scenarios in enumerate(result['sensitivity']['matrix_grid'], 26):
                for col, expected in enumerate(scenarios, 2):
                    formula = formulas.cell(row, col).value
                    self.assertIn(f'{chr(64+col)}$25', formula)
                    self.assertIn(f'$A{row}', formula)
                    self.assertIn('$B$19:$B$23', formula)
                    self.assertAlmostEqual(sheet.cell(row, col).value, expected)

    def test_databook_round_trip_and_upload_limit(self):
        sample = self.post('sample-lbo')
        response = self.client.post('/api/workbench/databook', headers=self.auth,
                                    data={'databook': (io.BytesIO(sample.data), 'sample.xlsx')})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json['data']['net_debt'], 30)
        response = self.client.post('/api/workbench/databook', headers=self.auth,
                                    data={'databook': (io.BytesIO(b'bad'), 'bad.xlsx')})
        self.assertEqual(response.status_code, 422)
        response = self.client.post('/api/workbench/databook', headers=self.auth,
                                    content_type='multipart/form-data; boundary=oversized', data=b'x' * (5*1024*1024+1))
        self.assertEqual(response.status_code, 413)

    def test_databook_requires_total_debt(self):
        book = Workbook()
        for row in [('LTM EBITDA', 100), ('Long Term Debt', 40), ('Cash', 10)]:
            book.active.append(row)
        stream = io.BytesIO()
        book.save(stream)
        stream.seek(0)
        response = self.client.post('/api/workbench/databook', headers=self.auth,
                                    data={'databook': (stream, 'partial.xlsx')})
        self.assertEqual(response.status_code, 422)

    def test_provider_error_is_sanitized(self):
        with patch('app.market.yf.Ticker') as ticker:
            type(ticker.return_value).info = PropertyMock(side_effect=TimeoutError('private provider message'))
            response = self.post('valuation', ticker='KO')
        self.assertEqual(response.status_code, 504)
        self.assertNotIn(b'private provider message', response.data)
