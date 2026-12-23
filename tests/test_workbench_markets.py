import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
from yfinance.exceptions import YFRateLimitError

from test_workbench_api import WorkbenchFixture


def price_history(count=80):
    rng = np.random.default_rng(12)
    days = pd.bdate_range('2024-01-02', periods=count)
    return pd.DataFrame({'Close': 100*np.exp(np.cumsum(rng.normal(.001, .015, count)))}, index=days)


class MarketTest(WorkbenchFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from app.market import cached_history, cached_comparable
        for fetch in (cached_history, cached_comparable):
            fetch.cache_clear()
            self.addCleanup(fetch.cache_clear)

    def test_history_expires_and_errors_are_not_cached(self):
        from app.market import ticker_history, Failure
        with patch('app.market.monotonic') as clock, patch('app.market.yf.Ticker') as ticker:
            clock.return_value = 120
            ticker.return_value.history_metadata = {'currency':'USD'}
            ticker.return_value.history.side_effect = [TimeoutError(), price_history(), price_history(81)]
            with self.assertRaises(Failure):
                ticker_history('KO', '1y')
            self.assertEqual(len(ticker_history('KO', '1y')[0]), 80)
            self.assertEqual(len(ticker_history('KO', '1y')[0]), 80)
            clock.return_value += 61
            self.assertEqual(len(ticker_history('KO', '1y')[0]), 81)

    def test_chart_compression_preserves_json(self):
        import gzip
        import json
        first = price_history()
        second = first.copy()
        second['Close'] += np.sin(np.arange(len(first)))
        with patch('app.market.yf.Ticker', side_effect=lambda t: SimpleNamespace(
                history=lambda **_: first if t == 'KO' else second)):
            args = dict(ticker1='KO', ticker2='PEP')
            plain = self.post('pairs', **args)
            self.auth['Accept-Encoding'] = 'gzip'
            compressed = self.post('pairs', **args)
            self.assertEqual(compressed.status_code, 200)
            self.assertLess(len(compressed.data), len(plain.data))
            self.assertEqual(json.loads(gzip.decompress(compressed.data)), plain.json)

    def test_rounding_small_portfolio_never_creates_short_positions(self):
        from app.market import allocate
        allocation = allocate(.04, np.full(6, 1/6))
        self.assertTrue((allocation >= 0).all())
        self.assertAlmostEqual(allocation.sum(), .04)

    def test_private_target_cannot_also_be_a_peer(self):
        result = self.post('comps', mode='private', target='ko', peers='KO', manual_ebitda=25)
        self.assertEqual(result.status_code, 422)
        self.assertIn('peers', result.json['fields'])

    def test_risk_blank_confidence_losses_and_local_seed(self):
        history = price_history()
        args = dict(ticker='KO',value=100000,horizon=5,confidence='')
        with patch('app.market.yf.Ticker') as ticker:
            ticker.return_value.history.return_value = history
            ticker.return_value.history_metadata = {'currency':'EUR'}
            state = np.random.get_state()
            try:
                np.random.seed(7)
                first = self.post('risk',**args)
                np.random.seed(7)
                second = self.post('risk',**args)
            finally:
                np.random.set_state(state)
            self.assertEqual(first.status_code,200,first.json)
            self.assertEqual(first.json, second.json)
            self.assertEqual(first.json['currency'],'EUR')
            data = first.json['data']
            self.assertEqual(data['confidence'],.95)
            for family in ('historical','parametric'):
                self.assertGreaterEqual(data['metrics'][family+'_es'],data['metrics'][family+'_var'])
            self.assertEqual(self.post('risk',**dict(args,horizon=0)).status_code,422)
            ticker.return_value.history.return_value = history.iloc[:0]
            self.assertEqual(self.post('risk',**dict(args,ticker='EMPTY')).status_code,502)

    def test_options_at_the_money_and_bad_correlation(self):
        history = price_history()
        with patch('app.market.yf.Ticker') as ticker:
            ticker.return_value.history.return_value = history
            ticker.return_value.history_metadata = {'currency':'CAD'}
            args = dict(ticker='KO', strike=history.Close.iloc[-1], rf_rate=0,days_expiry=30)
            response = self.post('options',**args)
            self.assertEqual(response.status_code,200,response.json)
            self.assertAlmostEqual(response.json['data']['call_price'], response.json['data']['put_price'])
            self.assertNotEqual(ticker.return_value.history.call_args.kwargs['period'], '10y')
            self.assertEqual(response.json['currency'],'CAD')
            self.assertEqual(self.post('options',**dict(args,model_choice='heston',heston_rho=1.1)).status_code,422)
            self.assertEqual(self.post('options',**dict(args,days_expiry=-1)).status_code,422)
        with patch('app.market.yf.Ticker') as ticker:
            ticker.return_value.options = []
            self.assertEqual(self.post('surface',ticker='KO').status_code,502)

    def test_black_scholes_reference_and_greek_axes(self):
        from app.pricing import black_scholes, generate_greeks_heatmap
        prices, greeks = black_scholes(100, 100, 1, .05, .2)
        self.assertAlmostEqual(prices['call'], 10.450584, places=5)
        self.assertAlmostEqual(prices['put'], 5.573526, places=5)
        self.assertAlmostEqual(greeks['call_delta'] - greeks['put_delta'], 1)
        heat = generate_greeks_heatmap(100, .05, .2)
        _, at_expiry = black_scholes(100, 80, 1, .05, .2)
        self.assertEqual(heat['delta_z'][0, -1], at_expiry['call_delta'])
        self.assertEqual(heat['gamma_z'][0, -1], at_expiry['gamma'])

    def test_heston_prices_match_discounted_terminal_payoffs(self):
        history = price_history()
        strike, rate, days = history.Close.iloc[-1], 5, 90
        state = np.random.get_state()
        try:
            np.random.seed(7)
            with patch('app.market.yf.Ticker') as ticker:
                ticker.return_value.history.return_value = history
                ticker.return_value.history_metadata = {'currency': 'USD'}
                response = self.post('options', ticker='KO', model_choice='heston',
                                     strike=strike, rf_rate=rate, days_expiry=days)
        finally:
            np.random.set_state(state)
        self.assertEqual(response.status_code, 200, response.json)
        data = response.json['data']
        self.assertEqual(data['model'], 'heston')
        prices = np.asarray(data['charts']['distribution']['data'][0]['x'], dtype=float)
        self.assertTrue(np.all(np.isfinite(prices) & (prices >= 0)))
        discount = np.exp(-rate / 100 * days / 365)
        for side, payoff in [('call', prices - strike), ('put', strike - prices)]:
            expected = discount * np.maximum(payoff, 0).mean()
            self.assertGreater(expected, 0)
            self.assertAlmostEqual(data[f'{side}_price'], expected)

    def test_pairs_aligns_by_trading_date_and_rejects_degenerate_spread(self):
        history = price_history()
        second = history.copy()
        second['Close'] *= np.exp(np.random.default_rng(92).normal(0, .01, len(second)))
        second = second.iloc[3:].drop(second.index[11])
        inputs = dict(ticker1='KO',ticker2='PEP',period='1y')
        with patch('app.market.yf.Ticker') as ticker:
            histories = {'KO':history, 'PEP':second, 'SAME':history*1.5,
                         'LATE':second.set_axis(second.index+pd.DateOffset(years=2))}
            ticker.side_effect = lambda t: SimpleNamespace(history=lambda **_: histories[t])
            response = self.post('pairs',**inputs)
            self.assertEqual(response.status_code,200,response.json)
            self.assertEqual(response.json['data']['dates'], second.index.strftime('%Y-%m-%d').tolist())
            self.assertEqual(response.json['data']['normalized_prices']['KO'][0],100)
            self.assertEqual(self.post('pairs',**dict(inputs,ticker2='KO')).status_code,422)
            self.assertEqual(self.post('pairs',**dict(inputs,ticker2='SAME')).status_code,422)
            self.assertEqual(self.post('pairs',**dict(inputs,ticker2='LATE')).status_code,422)

    def test_credit_reports_zero_debt_and_missing_metrics(self):
        history = price_history()
        date = pd.Timestamp('2024-03-31')
        bs = pd.DataFrame({date:{'Total Assets':1000,'Current Assets':500,'Current Liabilities':300,
                                'Total Liabilities Net Minority Interest':500,'Total Debt':0}})
        fin = pd.DataFrame({date:{'EBITDA':100,'EBIT':90,'Total Revenue':500}})
        with patch('app.market.yf.Ticker') as ticker:
            ticker.return_value.history.return_value = history
            ticker.return_value.history_metadata = {'currency':'EUR'}
            ticker.return_value.info = {'financialCurrency':'EUR','sharesOutstanding':20}
            ticker.return_value.balance_sheet = bs
            ticker.return_value.financials = fin
            response = self.post('credit',ticker='KO')
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(response.json['currency'],'EUR')
        self.assertEqual(response.json['asOf'],'2024-03-31')
        metrics = response.json['data']['metrics']
        self.assertEqual(metrics['pd'],0)
        self.assertEqual(metrics['leverage'],0)
        self.assertIsNone(metrics['z_score'])
        self.assertIsNone(metrics['interest_coverage'])

    def test_optimizer_cap_allocations_and_views(self):
        history = price_history()
        other = history.copy()
        other['Close'] *= np.exp(np.random.default_rng(5).normal(0,.04,len(other)))
        inputs = dict(tickers='INFY,TCS',amount=100000,max_weight=60,risk_free=0,user_views='INFY=20')
        with patch('app.market.yf.Ticker') as ticker:
            histories = {'INFY.NS':history, 'TCS.NS':other, 'SHORT.NS':other.iloc[:20], 'TCS.BO':other}
            ticker.side_effect = lambda t: SimpleNamespace(history=lambda **_: histories[t])
            self.assertEqual(self.post('optimizer',**dict(inputs,max_weight=40)).status_code,422)
            self.assertEqual(self.post('optimizer',**dict(inputs,tickers='INFY,INFY.NS')).status_code,422)
            response = self.post('optimizer',**inputs)
            self.assertEqual(response.status_code,200,response.json)
            self.assertEqual(self.post('optimizer',**dict(inputs,tickers='INFY,SHORT')).status_code,422)
            mixed = self.post('optimizer', **dict(inputs, tickers='INFY,TCS.BO', user_views='INFY=20,TCS.BO=11'))
            self.assertEqual(mixed.status_code, 200, mixed.json)
            self.assertAlmostEqual(mixed.json['data']['expected_returns']['TCS.BO'], 11)
        self.assertAlmostEqual(response.json['data']['expected_returns']['INFY.NS'],20)
        self.assertEqual(response.json['currency'],'INR')
        for row in response.json['data']['strategies'].values():
            self.assertAlmostEqual(sum(row['weights'].values()),1)
            self.assertLessEqual(max(row['weights'].values()),.600001)
            self.assertAlmostEqual(sum(a['money'] for a in row['allocations'].values()),100000)

    def test_comps_overrides_fx_exclusion_and_export(self):
        def fake(ticker):
            unit = 'EUR' if ticker=='EU' else 'USD'
            if ticker=='EURUSD=X':
                return SimpleNamespace(history=lambda **_:pd.DataFrame(),history_metadata={})
            return SimpleNamespace(info={'currency':unit,'financialCurrency':unit,'currentPrice':20,
                                          'sharesOutstanding':5_000_000,'totalDebt':12_000_000,
                                          'totalCash':2_000_000,'ebitda':10_000_000})
        with patch('app.market.yf.Ticker', side_effect=fake):
            response = self.post('comps',mode='public',target='KO',peers='EU,PEP',manual_ebitda=12,manual_net_debt=0)
        self.assertEqual(response.status_code,200,response.json)
        data = response.json['data']
        self.assertEqual(data['target']['net_debt'],0)
        self.assertEqual(data['target']['ebitda'],12_000_000)
        self.assertEqual(data['peer_median'],11)
        self.assertEqual(data['analysis']['excluded_tickers'][0]['ticker'],'EU')
        self.assertEqual(self.post('lbo.xlsx', **data['export_inputs']).status_code,200)
        edited = dict(data['export_inputs'], target_ebitda=13_000_000)
        self.assertEqual(self.post('lbo.xlsx', **edited).status_code,422)

    def test_search_returns_equities_only(self):
        quotes = [{'quoteType':'EQUITY','symbol':'KO','shortname':'Coca-Cola'}, {'quoteType':'OPTION','symbol':'other'}]
        with patch('app.market.requests.get') as get:
            get.return_value.json.return_value = {'quotes':quotes}
            response = self.post('search',q='coca cola & beverages')
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual([r['symbol'] for r in response.json['data']['results']],['KO'])

    def test_valuation_reports_financial_date_and_cashflow(self):
        statement = pd.Timestamp('2025-12-31')
        with patch('app.market.yf.Ticker') as ticker:
            ticker.return_value.info = dict(currency='CAD',financialCurrency='CAD',currentPrice=8,
                                            sharesOutstanding=10,totalDebt=5,totalCash=3)
            ticker.return_value.cashflow = pd.DataFrame({statement:{'Operating Cash Flow':15,'Capital Expenditure':-5}})
            response = self.post('valuation',ticker='KO')
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(response.json['currency'],'CAD')
        self.assertEqual(response.json['asOf'],'2025-12-31')
        self.assertEqual(response.json['data']['fcf'],10)
        self.assertEqual(response.json['data']['net_debt'],2)

    def test_surface_uses_live_chain_points(self):
        today = pd.Timestamp.now(tz='UTC').normalize()
        expiries = [(today+pd.Timedelta(days=n)).strftime('%Y-%m-%d') for n in (30,60)]
        with patch('app.market.yf.Ticker') as ticker:
            ticker.return_value.options = expiries
            ticker.return_value.option_chain.side_effect = [
                SimpleNamespace(calls=pd.DataFrame({'strike':[90,110],'volume':[10,20],'impliedVolatility':[.2,.25],
                                                    'lastTradeDate':[today,today]}),underlying={'currency':'CAD'}),
                SimpleNamespace(calls=pd.DataFrame({'strike':[90,110],'volume':[10,20],'impliedVolatility':[.21,.26],
                                                    'lastTradeDate':[today,today]}),underlying={'currency':'CAD'})]
            response = self.post('surface',ticker='KO')
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(response.json['currency'],'CAD')
        self.assertEqual(response.json['data']['chart']['data'][0]['type'],'surface')
        self.assertAlmostEqual(response.json['data']['z'][0][0],20)
        self.assertAlmostEqual(response.json['data']['z'][-1][-1],26)

    def test_surface_missing_implied_volatility_returns_sanitized_502(self):
        expiry = (pd.Timestamp.now(tz='UTC') + pd.Timedelta(days=30)).strftime('%Y-%m-%d')
        calls = pd.DataFrame({'strike': [90, 110], 'volume': [10, 20]})
        with patch('app.market.yf.Ticker') as ticker:
            ticker.return_value.options = [expiry]
            ticker.return_value.option_chain.return_value = SimpleNamespace(calls=calls, underlying={})
            response = self.post('surface', ticker='KO')
        self.assertEqual(response.status_code, 502, response.json)
        self.assertTrue(response.json['error'])
        self.assertNotIn(b'impliedVolatility', response.data)

    def test_rate_limit_is_sanitized(self):
        with patch('app.market.yf.Ticker') as ticker:
            ticker.return_value.history.side_effect = YFRateLimitError()
            self.assertEqual(self.post('risk',ticker='KO',value=100,horizon=1).status_code,429)
