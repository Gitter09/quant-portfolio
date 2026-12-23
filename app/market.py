from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from statistics import median
from time import monotonic

import numpy as np
import pandas as pd
import requests
import yfinance as yf

from .inputs import (Failure, chart, currency, currency_code, dates, line, number,
                     only, provider, response, symbol, symbols, text)
from .models import LBO_FIELDS, lbo, lbo_assumptions


# Bound concurrent Yahoo requests across all Flask requests on this instance.
_market_pool = ThreadPoolExecutor(max_workers=4)


def ticker_history(ticker, period='max', *, metadata=True):
    return cached_history(ticker, period, metadata, int(monotonic() // 60))


@lru_cache(maxsize=32)
def cached_history(ticker, period, metadata, minute):
    stock = yf.Ticker(ticker)
    hist = provider(stock.history, period=period, timeout=8, raise_errors=True)
    if hist.empty or 'Close' not in hist:
        raise Failure('No price history available', 'ticker', 502)
    hist = hist.sort_index().dropna(subset=['Close'])
    if hist.empty or not np.isfinite(hist['Close']).all() or hist['Close'].min() <= 0:
        raise Failure('No usable price history available', 'ticker', 502)
    info = (provider(lambda: stock.history_metadata, nullable=True) or {}) if metadata else {}
    return hist, currency_code(info.get('currency')), hist.index[-1].strftime('%Y-%m-%d')


def search(data):
    only(data, 'q')
    query = text(data, 'q', limit=80)
    if not query:
        raise Failure('Enter a search query', 'q')

    def quotes():
        res = requests.get('https://query2.finance.yahoo.com/v1/finance/search',
                           params={'q': query, 'quotesCount': 10}, headers={'User-Agent': 'Mozilla/5.0'}, timeout=5)
        res.raise_for_status()
        return res.json()['quotes']

    results = [{'symbol': item['symbol'], 'name': item.get('shortname', item['symbol']),
                'exch': item.get('exchange')} for item in provider(quotes) if item.get('quoteType') == 'EQUITY']
    return response({'results': results})


def valuation(data):
    only(data, 'ticker', 'fetch')
    ticker = symbol(data)
    stock = yf.Ticker(ticker)
    info = provider(lambda: stock.info)
    cash_flow = provider(lambda: stock.cashflow)
    unit = currency_code(info.get('currency'))
    reported = currency_code(info.get('financialCurrency'))
    price = info.get('currentPrice') or info.get('regularMarketPrice') or info.get('previousClose')
    shares = info.get('sharesOutstanding')
    if not price or not shares or not unit or not reported or cash_flow.empty:
        raise Failure('Valuation fundamentals are unavailable', 'ticker', 502)
    as_of = cash_flow.columns.max()
    current = cash_flow[as_of]
    fcf = current.get('Free Cash Flow', np.nan)
    if not np.isfinite(fcf):
        operations = current.get('Operating Cash Flow', current.get('Total Cash From Operating Activities', np.nan))
        fcf = operations + current.get('Capital Expenditure', current.get('Capital Expenditures', np.nan))
    if not np.isfinite(fcf):
        raise Failure('Free cash flow is unavailable', 'ticker', 502)
    debt, cash = info.get('totalDebt'), info.get('totalCash')
    ebitda = info.get('ebitda')
    fx = fx_rate(reported, unit) if reported != unit else None
    rate = fx['rate'] if fx else 1
    statement_date = as_of.date().isoformat()
    return response(dict(name=info.get('shortName',ticker), ticker=ticker, price=price, current_price=price,
                         shares=shares, fcf=fcf*rate, net_debt=(debt-cash)*rate if debt is not None and cash is not None else None,
                         ebitda=ebitda*rate if ebitda is not None else None, beta=info.get('beta'), currency=unit,
                         provenance={'fcfAsOf':statement_date,'fx':fx}), as_of=statement_date,currency=unit)


def pairs(data):
    only(data, 'ticker1', 'ticker2', 'period')
    first, second = symbol(data, 'ticker1'), symbol(data, 'ticker2')
    period = text(data, 'period', '1y', choices=('1mo', '3mo', '6mo', '1y', '2y', '5y', '10y', 'max', 'ytd'))
    if first == second:
        raise Failure('Choose two different tickers', 'ticker2')
    hist1, hist2 = _market_pool.map(
        lambda ticker: ticker_history(ticker, period, metadata=False)[0], (first, second))
    aligned = pd.concat([daily_close(hist1), daily_close(hist2)], axis=1, join='inner').sort_index()
    if len(aligned) < 10:
        raise Failure('Insufficient overlapping price history', 'period')
    a, b = (aligned.iloc[:, i].to_numpy() for i in range(2))
    y, x = np.log(a), np.log(b)
    if np.std(x) <= 1e-12 or np.std(y) <= 1e-12:
        raise Failure('Spread has no usable variance', 'period')
    from statsmodels.regression.linear_model import OLS
    from statsmodels.tools.tools import add_constant
    from statsmodels.tsa.stattools import coint

    fit = OLS(y, add_constant(x)).fit()
    spread = fit.resid
    sigma = np.std(spread, ddof=1)
    if sigma <= 1e-12:
        raise Failure('Spread has no usable variance', 'period')
    z = (spread-spread.mean()) / sigma
    p = coint(y, x)[1]
    days = aligned.index.tolist()
    normalized = {first: a / a[0] * 100, second: b / b[0] * 100}
    return response(dict(t1=first, t2=second, dates=days, normalized_prices=normalized, spread=spread,
                         z_score=z, metrics=dict(alpha=fit.params[0], beta=fit.params[1], p_value=p,
                         r_squared=fit.rsquared, stationary=p < .05, current_z=z[-1]),
                         charts={'normalized': chart('Prices rebased to 100', *(line(days, values, t) for t, values in normalized.items())),
                                 'z_score': chart('Spread z-score', line(days, z, 'Spread'),
                                                  *(line([days[0], days[-1]], [v, v], f'{v:+}') for v in (-2, 2)))}),
                    as_of=days[-1])


def risk(data):
    from scipy.stats import norm
    from . import pricing

    only(data, 'ticker', 'value', 'confidence', 'horizon')
    ticker = symbol(data)
    amount = number(data, 'value', low=.01)
    confidence = number(data, 'confidence', .95, low=.5, high=.999)
    horizon = number(data, 'horizon', low=1, high=252, integer=True)
    history, unit, as_of = ticker_history(ticker)
    returns = history['Close'].pct_change().dropna()
    if len(returns) < 20:
        raise Failure('Insufficient price history', 'ticker')
    mean, sigma = returns.mean(), returns.std()
    alpha = 1-confidence
    tail = norm.ppf(alpha)
    scale = np.sqrt(horizon)
    cutoff = returns.quantile(alpha)
    metrics = dict(parametric_var=amount*max(0, -mean*horizon - sigma*tail*scale),
                   parametric_es=amount*max(0, -mean*horizon+sigma*norm.pdf(tail)*scale/alpha),
                   historical_var=amount*max(0, -cutoff)*scale,
                   historical_es=amount*max(0, -returns[returns <= cutoff].mean())*scale,
                   mean_return=mean, sigma=sigma, data_points=len(returns))
    stress = {}
    for name, start, end in [('2008 Financial Crisis', '2008-09-01', '2008-11-30'),
                             ('COVID-19 Crash', '2020-02-15', '2020-03-23'),
                             ('2022 Tech Sell-off', '2022-01-01', '2022-06-30')]:
        close = history['Close'].loc[start:end]
        loss = 1 - close.min() / close.iloc[0] if len(close) >= 2 else None
        stress[name] = dict(loss=amount*loss, percent=100*loss) if loss is not None else None
    # Risk scenarios use zero expected return, not the historical sample mean.
    paths, distribution = pricing.simulate(amount, horizon/252, 0, sigma*np.sqrt(252), horizon)
    axis = list(range(horizon + 1))
    return response(dict(ticker=ticker, confidence=confidence, horizon=horizon, metrics=metrics, stress=stress,
                         charts={'paths': chart('Simulated portfolio values', *(line(axis, p, 'Path', showlegend=False) for p in paths)),
                                 'distribution': chart('Terminal portfolio values', dict(type='histogram', x=distribution))}),
                    as_of=as_of, currency=unit)


def surface(data):
    from scipy.interpolate import griddata
    from scipy.spatial import QhullError

    only(data, 'ticker')
    ticker = symbol(data)
    stock = yf.Ticker(ticker)
    today = pd.Timestamp.now(tz='UTC').normalize().tz_localize(None)
    rows, trade_dates, underlying = [], [], {}
    for expiry in provider(lambda: stock.options)[:8]:
        days = (pd.Timestamp(expiry) - today).days
        if days < 0:
            continue
        chain = provider(stock.option_chain, expiry)
        if chain.calls is None or not {'volume', 'impliedVolatility', 'strike'}.issubset(chain.calls):
            continue
        underlying = chain.underlying or underlying
        calls = chain.calls
        valid = calls[(calls['volume'] > 0) & (calls['impliedVolatility'] > .001)]
        rows.extend((strike, days, iv*100) for strike,iv in valid[['strike','impliedVolatility']].itertuples(index=False,name=None)
                    if np.isfinite(strike) and np.isfinite(iv))
        if 'lastTradeDate' in valid:
            trade_dates.extend(valid['lastTradeDate'].dropna().tolist())
    if len(rows) < 3:
        raise Failure('No usable option chain', 'ticker', 502)
    strikes, days, ivs = np.asarray(rows).T
    x, y = np.meshgrid(np.linspace(strikes.min(),strikes.max(),30),np.linspace(days.min(),days.max(),15))
    try:
        z = griddata((strikes,days),ivs,(x,y),method='linear')
    except QhullError as exc:
        raise Failure('Insufficient distinct strikes or expirations for a surface', 'ticker', 502) from exc
    unit = currency_code(underlying.get('currency'))
    as_of = max(trade_dates).date().isoformat() if trade_dates else None
    return response(dict(ticker=ticker,x=x,y=y,z=z, chart=chart('Implied volatility (%)',
                    dict(type='surface',x=x,y=y,z=z), scene={'xaxis':{'title':'Strike'},
                    'yaxis':{'title':'Days to expiry'},'zaxis':{'title':'Implied volatility (%)'}})),
                    as_of=as_of,currency=unit)


def options(data):
    from scipy.stats import kurtosis, skew
    from . import pricing

    only(data, 'ticker', 'period_num', 'period_unit', 'strike', 'rf_rate', 'days_expiry', 'model_choice',
         'heston_rho', 'heston_kappa', 'heston_xi')
    ticker = symbol(data)
    unit = text(data, 'period_unit', 'y', choices=('d','mo','y'))
    period = number(data, 'period_num', 1, low=1, high={'d': 3650, 'mo': 120, 'y': 10}[unit], integer=True)
    days = number(data, 'days_expiry', 30, low=1, high=730)
    model = text(data, 'model_choice', 'gbm', choices=('gbm', 'heston'))
    rho = number(data, 'heston_rho', -.7, low=-1, high=1)
    kappa = number(data, 'heston_kappa', 2, low=0, high=20)
    xi = number(data, 'heston_xi', .3, low=0, high=5)
    strike = number(data, 'strike', low=.00001) if data.get('strike') not in (None, '') else None
    rate = number(data, 'rf_rate', low=-50, high=100) if data.get('rf_rate') not in (None, '') else None
    # Include a buffer for weekends, holidays and the inclusive start date.
    days_back = period * {'d': 1, 'mo': 31, 'y': 366}[unit] + 10
    lookback = f'{days_back}d' if days_back < 3650 else '10y'
    history, curr, as_of = ticker_history(ticker, lookback)
    end = history.index[-1]
    offset = pd.DateOffset(**{{'d':'days', 'mo':'months', 'y':'years'}[unit]: period})
    observed = history[history.index >= end-offset]
    price, vol, returns = pricing.price_and_volatility(observed)
    if price <= 0 or not np.isfinite(vol) or vol <= 0:
        raise Failure('Insufficient nonconstant price history', 'period_num')
    if rate is None:
        tnx, _, rate_date = ticker_history('^TNX', '5d', metadata=False)
        rate, rate_source = float(tnx['Close'].iloc[-1]), {'source': 'market', 'ticker': '^TNX', 'asOf': rate_date}
    else:
        rate_source = {'source': 'manual'}
    strike_source = 'market' if strike is None else 'manual'
    strike = price if strike is None else strike
    term = days/365
    reference, greeks = pricing.black_scholes(price, strike, term, rate/100, vol)
    heat = pricing.generate_greeks_heatmap(price, rate/100, vol)
    steps = max(5, int(term * 252))
    paths, final = pricing.simulate(price, term, rate/100, vol, steps,
                                    heston=(kappa, xi, rho) if model == 'heston' else None)
    if not np.isfinite(final).all() or (final < 0).any():
        raise Failure('Invalid simulated prices. Check the model assumptions.')
    discount = np.exp(-rate/100*term)
    simulated_call = np.maximum(final-strike, 0).mean()*discount
    estimates = reference
    if model == 'heston':
        estimates = dict(call=simulated_call, put=np.maximum(strike-final, 0).mean()*discount)
    chart_dates = dates(observed.index)
    axis = np.linspace(0, days, steps + 1).tolist()
    price_trace = line(chart_dates, observed['Close'].tolist(), ticker)
    if {'Open','High','Low'}.issubset(observed.columns):
        price_trace = dict(type='candlestick', x=chart_dates, name=ticker,
                           **{k.lower(): observed[k].tolist() for k in ('Open','High','Low','Close')})
    charts = {'price': chart('Price history', price_trace),
              'paths': chart('Simulated paths', *(line(axis, p, 'Path', showlegend=False) for p in paths)),
              'distribution': chart('Terminal prices', dict(type='histogram', x=final)),
              **{key: chart(f'{key.title()} sensitivity', dict(type='heatmap', x=heat['expirations'], y=heat['strikes'], z=heat[key+'_z'])) for key in ('delta','gamma')}}
    return response(dict(ticker=ticker, model=model, price=price, sigma=vol*100,
                         skew=skew(returns), kurtosis=kurtosis(returns),
                         strike=strike, rf_rate=rate, days_expiry=days, call_price=estimates['call'],
                         put_price=estimates['put'], black_scholes=reference, greeks=greeks,
                         mc_price=round(simulated_call, 2), prob_itm=round((final > strike).mean()*100, 2), charts=charts,
                         provenance={'rf_rate': rate_source, 'strike': strike_source}),
                    source='mixed' if 'manual' in (rate_source['source'], strike_source) else 'market',
                    as_of=as_of, currency=curr)


def daily_close(history):
    return history['Close'].groupby(dates(history.index)).last()


def adjusted_prices(tickers):
    def prices(ticker):
        hist, _, _ = ticker_history(ticker, '5y', metadata=False)
        return daily_close(hist).rename(ticker)

    return pd.concat(_market_pool.map(prices, tickers), axis=1, join='inner').sort_index()


def allocate(amount, weights):
    cents = round(amount * 100)
    exact = weights * cents
    whole = np.floor(exact)
    remaining = cents - int(whole.sum())
    whole[np.argsort(whole - exact, kind='stable')[:remaining]] += 1
    return whole / 100


def optimizer(data):
    only(data, 'tickers', 'amount', 'risk_free', 'max_weight', 'confidence_level', 'user_views')
    selected = [t if t.endswith(('.NS','.BO')) else t + '.NS' for t in symbols(data, 'tickers')]
    if len(selected) < 2 or len(set(selected)) != len(selected):
        raise Failure('Provide at least two distinct exchange tickers', 'tickers')
    amount = number(data, 'amount', low=.01, high=1e12)
    if round(amount, 2) != amount:
        raise Failure('Enter at most two decimal places', 'amount')
    rf = number(data, 'risk_free', 5, low=-99, high=100) / 100
    cap = number(data, 'max_weight', low=.01, high=100) / 100
    confidence = number(data, 'confidence_level', .95, low=.5, high=.999)
    if cap*len(selected) < 1-1e-12:
        raise Failure('Weight cap is infeasible for this number of assets', 'max_weight')
    raw_views = data.get('user_views', '')
    if isinstance(raw_views, str):
        if len(raw_views) > 450:
            raise Failure('Too many views', 'user_views')
        entries = [entry.strip().split('=') for entry in raw_views.split(',')] if raw_views.strip() else []
        if any(len(entry) != 2 for entry in entries) or len({entry[0].strip().upper() for entry in entries}) != len(entries):
            raise Failure('Views must use TICKER=return percentage', 'user_views')
        raw_views = dict(entries)
    if not isinstance(raw_views, dict) or len(raw_views) > len(selected):
        raise Failure('Invalid views', 'user_views')
    views = {}
    for key, raw in raw_views.items():
        t = symbol({'user_views': key}, 'user_views')
        t = t if t.endswith(('.NS','.BO')) else t + '.NS'
        if t not in selected or t in views:
            raise Failure('Views must name distinct selected tickers', 'user_views')
        views[t] = number({'user_views': raw}, 'user_views', low=-99, high=1000)/100
    prices = adjusted_prices(selected)
    if len(prices) < 30:
        raise Failure('Insufficient aligned price history', 'tickers')
    from skfolio.optimization import HierarchicalRiskParity, MeanRisk, ObjectiveFunction
    from skfolio.cluster import HierarchicalClustering
    from skfolio import RiskMeasure

    observed = prices.pct_change().dropna()
    if (observed.std() <= 1e-12).any():
        raise Failure('A selected asset has no usable return variance', 'tickers')
    estimated = observed.copy() if views else observed
    for ticker, annual_return in views.items():
        estimated[ticker] += annual_return/252 - observed[ticker].mean()
    rf_daily = (1+rf)**(1/252)-1
    mvo = MeanRisk(objective_function=ObjectiveFunction.MAXIMIZE_RATIO, risk_measure=RiskMeasure.VARIANCE,
                   risk_free_rate=rf_daily, max_weights=cap)
    if cap*len(selected) <= 1+1e-12:
        mvo_weights = np.full(len(selected), 1/len(selected))
    else:
        best_weights = np.clip(1 - cap * np.arange(len(selected)), 0, cap)
        if best_weights @ np.sort(estimated.mean())[::-1] <= rf_daily:
            mvo = MeanRisk(objective_function=ObjectiveFunction.MINIMIZE_RISK, max_weights=cap)
        try:
            mvo_weights = mvo.fit(estimated).weights_
        except (ValueError, ArithmeticError) as exc:
            raise Failure('No feasible mean-variance portfolio', 'tickers') from exc
    clustering = HierarchicalClustering(max_clusters=2) if len(selected) < 4 else None
    try:
        hrp_weights = HierarchicalRiskParity(max_weights=cap, hierarchical_clustering_estimator=clustering).fit(observed).weights_
    except (ValueError, ArithmeticError) as exc:
        raise Failure('No feasible risk parity portfolio', 'max_weight') from exc
    results, performances = {}, []
    date_axis = observed.index.tolist()
    for name, w in [('MVO', mvo_weights), ('HRP', hrp_weights)]:
        w = np.maximum(w, 0)
        w /= w.sum()
        if (w > cap+1e-6).any() or not np.isfinite(w).all():
            raise Failure('Optimizer did not meet the weight constraint', 'max_weight')
        actual = observed.to_numpy() @ w
        expected = estimated.to_numpy() @ w
        yearly = expected.mean()*252
        vol = actual.std(ddof=1)*np.sqrt(252)
        cutoff = np.quantile(actual, 1-confidence)
        costs = allocate(amount, w)
        results[name] = dict(weights=dict(zip(selected, w)), allocations={t: dict(weight=wi*100, money=cost) for t,wi,cost in zip(selected,w,costs)},
                             metrics={'Expected Return': yearly * 100, 'Volatility': vol*100,
                                      'Sharpe Ratio': (yearly-rf)/vol if vol else None,
                                      'VaR': max(0,-cutoff)*100, 'CVaR': max(0,-actual[actual<=cutoff].mean())*100})
        performances.append(line(date_axis, (np.cumprod(1+actual)-1)*100, name))
    n = len(selected)
    samples = np.random.default_rng().dirichlet(np.ones(n), 1200) - 1/n
    scales = np.minimum(1, (cap-1/n)/np.maximum(samples.max(axis=1), 1e-12))
    weights = 1/n + samples*scales[:, None]
    sample_ret = weights @ estimated.mean().to_numpy() * 25200
    sample_vol = np.sqrt(np.maximum(0, np.einsum('ij,jk,ik->i',weights,observed.cov().to_numpy()*252,weights)))*100
    corr = observed.corr().to_numpy()
    return response(dict(strategies=results, expected_returns={t: v*252*100 for t,v in estimated.mean().items()},
                         confidence_level=confidence, amount=amount, charts={
                         'frontier': chart('Feasible allocations: volatility and return (%)', {'type':'scatter','mode':'markers','x':sample_vol,'y':sample_ret,'name':'Feasible allocations'},
                                           *(dict(type='scatter',mode='markers',name=k,x=[v['metrics']['Volatility']],y=[v['metrics']['Expected Return']]) for k,v in results.items())),
                         'correlation': chart('Daily return correlations', dict(type='heatmap', x=selected, y=selected, z=corr)),
                         'performance': chart('Historical portfolio performance (%)', *performances)}),
                    source='mixed', as_of=date_axis[-1], currency='INR')


def credit(data):
    from scipy.stats import norm
    from . import pricing

    only(data, 'ticker')
    ticker = symbol(data)
    hist, quote_currency, market_date = ticker_history(ticker, '1y')
    stock = yf.Ticker(ticker)
    info = provider(lambda: stock.info)
    bs = provider(lambda: stock.balance_sheet)
    fin = provider(lambda: stock.financials)
    unit = currency_code(info.get('financialCurrency'))
    if bs.empty or fin.empty or not unit:
        raise Failure('Reported financials are unavailable', 'ticker', 502)
    common = bs.columns.intersection(fin.columns)
    if common.empty:
        raise Failure('Statements have no matching reporting date', 'ticker', 502)
    statement_date = common.max()
    bs, fin = bs[statement_date], fin[statement_date]

    def value(row, key):
        raw = row.get(key)
        return float(raw) if raw is not None and np.isfinite(raw) else None

    assets, ca, cl, liabilities, retained, debt = (value(bs, key) for key in ('Total Assets','Current Assets',
        'Current Liabilities','Total Liabilities Net Minority Interest','Retained Earnings','Total Debt'))
    ebit, ebitda, sales, interest = (value(fin,key) for key in ('EBIT','EBITDA','Total Revenue','Interest Expense'))
    if ebitda is None:
        ebitda = value(info, 'ebitda')
    if debt is None:
        debt = value(info, 'totalDebt')
    shares = value(info,'sharesOutstanding')
    price, sigma, _ = pricing.price_and_volatility(hist)
    market_cap = price*shares if shares and shares > 0 else None
    fx = None
    if market_cap is not None and quote_currency != unit:
        fx = fx_rate(quote_currency, unit) if quote_currency else None
        market_cap = market_cap*fx['rate'] if fx else None
    if any(x is None for x in (assets, ca, cl, liabilities, retained, ebit, sales, market_cap)) or assets <= 0 or liabilities <= 0:
        components, z, zone = None, None, None
    else:
        components = dict(A=(ca-cl)/assets, B=retained/assets, C=ebit/assets, D=market_cap/liabilities, E=sales/assets)
        z = sum(w*v for w,v in zip((1.2,1.4,3.3,.6,1),components.values()))
        zone = 'Safe' if z > 2.99 else 'Grey' if z > 1.81 else 'Distress'
    r = .04
    pd_value, distance = None, None
    if debt == 0:
        pd_value = 0
    elif debt and debt > 0 and market_cap and market_cap > 0 and np.isfinite(sigma) and sigma > 0:
        total = debt+market_cap
        vol = sigma*market_cap/total
        distance = (np.log(total/debt)+r-.5*vol**2)/vol
        pd_value = norm.cdf(-distance)*100
    ladder = {'Current debt': debt, **{f'{i}× EBITDA': i*ebitda if ebitda is not None and ebitda > 0 else None for i in (3,4,5)}}
    metrics = dict(z_score=z,z_zone=zone,components=components,total_debt=debt,ebitda=ebitda,
                   leverage=debt/ebitda if debt is not None and ebitda and ebitda > 0 else None,
                   interest_coverage=ebitda/abs(interest) if interest and ebitda is not None else None,
                   headroom=4*ebitda-debt if debt is not None and ebitda and ebitda > 0 else None, pd=pd_value, dd=distance)
    return response(dict(ticker=ticker, company_name=info.get('shortName', ticker),metrics=metrics, debt_ladder=ladder,
                         assumptions={'risk_free_rate':r,'horizon_years':1,'probability_unit':'percent'},
                         provenance={'financialsAsOf':statement_date.date().isoformat(),'marketAsOf':market_date,'fx':fx},
                         charts={'debt_ladder':chart(f'Debt capacity ({unit})',dict(type='bar',orientation='h',x=list(ladder.values()),y=list(ladder))),
                                 **({'z_score':chart('Altman Z-score',dict(type='indicator',mode='number+gauge',value=z))} if z is not None else {})}),
                    source='mixed', as_of=statement_date.date().isoformat(),currency=unit)


def fx_rate(foreign, base):
    # Yahoo quote subunits are not ISO currencies; convert them before requesting FX.
    subunits = {'GBp': ('GBP', .01), 'ZAc': ('ZAR', .01), 'ILA': ('ILS', .01)}
    original, factor = subunits.get(foreign, (foreign, 1))
    original_base, base_factor = subunits.get(base, (base, 1))
    pair = f'{foreign}/{base}'
    if original == original_base:
        return dict(pair=pair, rate=factor/base_factor, source='currency denomination', asOf=None)
    history, _, observed = ticker_history(f'{original}{original_base}=X', '5d', metadata=False)
    return dict(pair=pair, rate=float(history['Close'].iloc[-1])*factor/base_factor, source='Yahoo Finance', asOf=observed)


def comparable(ticker):
    # FX normalization and manual overrides mutate the per-request record.
    return cached_comparable(ticker, int(monotonic() // 60)).copy()


@lru_cache(maxsize=128)
def cached_comparable(ticker, minute):
    info = provider(lambda: yf.Ticker(ticker).info)
    unit = currency_code(info.get('currency'))
    reporting_unit = currency_code(info.get('financialCurrency'))
    price = info.get('currentPrice') or info.get('regularMarketPrice') or info.get('previousClose')
    shares = info.get('sharesOutstanding')
    if not unit or not reporting_unit or not price or not shares:
        raise Failure('Comparable company fundamentals are incomplete', 'ticker', 502)
    raw = dict(ticker=ticker, price=price, market_cap=price*shares, shares=shares,
               net_debt=None, ebitda=info.get('ebitda'), currency=unit, financial_currency=reporting_unit)
    if info.get('totalDebt') is not None and info.get('totalCash') is not None:
        raw['net_debt'] = info['totalDebt'] - info['totalCash']
    return raw


def comps(data):
    only(data,'mode','target','peers','manual_ebitda','manual_net_debt','currency',*LBO_FIELDS)
    mode = text(data, 'mode', 'public', choices=('public','private'))
    tickers = symbols(data,'peers')
    target_ticker = symbol(data,'target') if mode=='public' else text(data,'target','',limit=60) or 'Private target'
    if target_ticker.upper() in tickers:
        raise Failure('Target must not be a peer', 'peers')
    settings = lbo_assumptions(data)
    has_ebitda = data.get('manual_ebitda') not in ('',None)
    has_debt = data.get('manual_net_debt') not in ('',None)
    if mode=='private' and not has_ebitda:
        raise Failure('Enter target EBITDA or import a databook first', 'manual_ebitda')
    manual_ebitda = number(data,'manual_ebitda',low=1e-9) if has_ebitda else None
    manual_debt = number(data,'manual_net_debt') if has_debt else None
    requested_unit = currency(data) if 'currency' in data and data['currency'] else None
    target = comparable(target_ticker) if mode=='public' else None
    unit = requested_unit or (target['currency'] if target else None)
    rates = {}
    excluded, peers = [], []

    def normalize(company):
        provenance = {}
        for key in ('price','market_cap','net_debt','ebitda'):
            if company[key] is None:
                continue
            source = company['currency'] if key in ('price','market_cap') else company['financial_currency']
            if source != unit:
                if source not in rates:
                    rates[source] = fx_rate(source, unit)
                company[key] *= rates[source]['rate']
                provenance[key] = rates[source]
        company['currency'] = unit
        if not all(np.isfinite(company[k]) for k in ('price','market_cap','shares')):
            raise Failure('Comparable company fundamentals are incomplete', 'ticker', 502)
        return provenance

    if target:
        # Overrides are in the display currency and never pass through FX.
        if has_ebitda:
            target['ebitda'] = None
        if has_debt:
            target['net_debt'] = None
        target_fx = normalize(target)
    else:
        target = dict(ticker=target_ticker,price=None,market_cap=None,shares=None,net_debt=None,ebitda=None)
        target_fx = {}
    pending = [(ticker, _market_pool.submit(comparable, ticker)) for ticker in tickers]
    for ticker, future in pending:
        try:
            peer = future.result()
            if unit is None:
                unit = peer['currency']
            peer['fx'] = normalize(peer)
        except Failure as exc:
            if exc.status in (429,504):
                raise
            excluded.append({'ticker':ticker,'reason':'Fundamentals or FX unavailable'})
            continue
        ebitda, debt = peer['ebitda'], peer['net_debt']
        if ebitda is None or debt is None or not np.isfinite([ebitda,debt]).all() or ebitda <= 0:
            excluded.append({'ticker':ticker,'reason':'Missing fundamentals or nonpositive EBITDA'})
            continue
        peer['ev'] = peer['market_cap'] + debt
        peer['multiple'] = peer['ev']/ebitda
        if not 0 < peer['multiple'] < 150:
            excluded.append({'ticker':ticker,'reason':'Multiple outside usable range'})
            continue
        peers.append(peer)
    if not peers:
        raise Failure('No usable peers in the target currency', 'peers', 502)
    peer_median = median(item['multiple'] for item in peers)
    scale = 1e7 if unit=='INR' else 1e6
    if has_ebitda:
        target['ebitda'] = manual_ebitda*scale
    if has_debt:
        target['net_debt'] = manual_debt*scale
    elif mode=='private':
        target['net_debt'] = 0
    ebitda, debt = target['ebitda'], target['net_debt']
    if ebitda is None or debt is None or not np.isfinite([ebitda,debt]).all() or ebitda <= 0:
        raise Failure('Target EBITDA and net debt are required', 'manual_ebitda')
    target['currency'] = unit
    target['ev'] = target['market_cap'] + debt if target['market_cap'] is not None else None
    target['multiple'] = target['ev']/ebitda if target['ev'] is not None else None
    ev = ebitda*peer_median
    analysis = dict(implied_ev=ev, implied_equity=ev-debt,
                    implied_price=(ev-debt)/target['shares'] if target['shares'] else None,
                    excluded_tickers=excluded, display_scale=scale,
                    provenance={'ebitda':'manual' if has_ebitda else 'market','net_debt':'manual' if has_debt else 'assumed' if mode=='private' else 'market', 'fx':target_fx},
                    chart=chart('Peer EV / EBITDA',dict(type='bar',x=[p['ticker'] for p in peers],y=[p['multiple'] for p in peers])))
    scenario = dict(mode='comps',target_ebitda=ebitda,peer_median=peer_median,currency=unit,**settings)
    analysis['lbo'] = lbo(scenario)
    return response(dict(target=target, peers=peers, peer_median=peer_median, analysis=analysis,
                         export_inputs={**scenario,'target':target,'peers':peers}),
                    source='mixed' if has_ebitda or has_debt else 'market', currency=unit)
