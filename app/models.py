from functools import cache

from .inputs import Failure, currency, number, only, text

LBO_FIELDS = ('lbo_irr', 'lbo_years', 'lbo_leverage', 'lbo_fcf', 'lbo_exit_mult')
LBO_INPUTS = dict(zip(LBO_FIELDS, ((20, 0, 1000), (5, .01, 50), (4.5, 0, 100), (50, 0, 100), (0, 0, 150))))


def lbo_assumptions(data):
    return {k: number(data, k, default, low=lo, high=hi) for k, (default, lo, hi) in LBO_INPUTS.items()}


def lbo(data):
    only(data, 'mode', 'currency', 'target_ebitda', 'peer_median', 'exit_ebitda', 'debt_paydown',
         'target', 'peers', *LBO_FIELDS)
    mode = text(data, 'mode', choices=('comps', 'explicit', 'illustrative'))
    values = lbo_assumptions(data)
    irr, years, leverage, fcf, exit_multiple = (values[key] for key in LBO_FIELDS)
    entry = number(data, 'target_ebitda', low=1e-9)
    peer_median = number(data, 'peer_median', 0, low=0, high=150)
    if mode == 'comps':
        if 'exit_ebitda' in data or 'debt_paydown' in data:
            raise Failure('Explicit assumptions require explicit mode', 'mode')
        exit_ebitda, paydown = entry, entry * (fcf / 100) * years
        if not exit_multiple:
            exit_multiple = peer_median
    else:
        if 'target' in data or 'peers' in data or 'lbo_fcf' in data:
            raise Failure('Comparable-company inputs require comps mode', 'mode')
        exit_ebitda = number(data, 'exit_ebitda', low=1e-9)
        paydown = number(data, 'debt_paydown', low=0)
    if exit_multiple <= 0:
        raise Failure('Enter a positive exit or peer multiple', 'lbo_exit_mult')

    def scenario(lev, mult):
        debt = entry * lev
        exit_debt = max(0, debt - paydown)
        exit_ev = exit_ebitda * mult
        if mult <= 0 or lev < 0 or exit_ev < exit_debt:
            return None
        equity = (exit_ev - exit_debt) / (1 + irr / 100) ** years
        ev = debt + equity
        return dict(ev=ev, sponsor_equity=equity, entry_multiple=ev / entry,
                    entry_debt=debt, exit_debt=exit_debt, exit_ev=exit_ev)

    result = scenario(leverage, exit_multiple)
    if result is None:
        raise Failure('Exit debt exceeds enterprise value', 'lbo_leverage')
    step = 1 if mode == 'comps' else .5
    levs = [leverage + i * .5 for i in range(-2, 3)]
    exits = [exit_multiple + i * step for i in range(-2, 3)]
    matrix = [[value['ev'] if (value := scenario(lev, mult)) else None for mult in exits] for lev in levs]
    return {**result, 'mode': mode, 'assumptions': {**values, 'target_ebitda': entry,
            'exit_ebitda': exit_ebitda, 'debt_paydown': paydown, 'exit_multiple': exit_multiple,
            'peer_median': peer_median}, 'sensitivity': {'leverage': levs, 'exit_multiples': exits,
                                                         'matrix': matrix}}


DCF_FIELDS = ('ticker', 'currency', 'method', 'fcf', 'shares', 'current_price', 'net_debt',
              'ebitda', 'growth_rate', 'discount_rate', 'terminal_rate')


def dcf(data):
    only(data, *DCF_FIELDS)
    method = text(data, 'method', 'growth', choices=('growth', 'multiple'))
    ticker = text(data, 'ticker', '', limit=60)
    unit = currency(data)
    fcf = number(data, 'fcf')
    shares = number(data, 'shares', low=1e-9)
    price = number(data, 'current_price', 0, low=0)
    debt = number(data, 'net_debt', 0)
    ebitda = number(data, 'ebitda', None if method == 'multiple' else 0, low=0 if method == 'multiple' else None)
    growth = number(data, 'growth_rate', low=-99, high=1000) / 100
    discount = number(data, 'discount_rate', low=.01, high=1000) / 100
    terminal = number(data, 'terminal_rate', low=-99 if method == 'growth' else 1e-9, high=1000)
    if method == 'growth':
        terminal /= 100
        if terminal >= discount:
            raise Failure('Terminal growth must be below the discount rate', 'terminal_rate')
    years = 5
    projected = [fcf * (1 + growth) ** year for year in range(1, years + 1)]
    final_ebitda = ebitda * (1 + growth) ** years

    @cache
    def discounted_flows(wacc):
        return sum(flow / (1 + wacc)**year for year, flow in enumerate(projected, 1))

    def value(wacc, term):
        if wacc <= 0 or (method == 'growth' and (term >= wacc or term <= -1)) or (method == 'multiple' and term <= 0):
            return None
        pv_fcf = discounted_flows(wacc)
        terminal_value = final_ebitda * term if method == 'multiple' else projected[-1] * (1 + term) / (wacc - term)
        pv_terminal = terminal_value / (1 + wacc)**years
        ev = pv_fcf + pv_terminal
        return dict(intrinsic_value=(ev-debt)/shares, enterprise_value=ev, equity_value=ev-debt,
                    pv_fcf=pv_fcf, pv_terminal=pv_terminal)

    result = value(discount, terminal)
    step = 1 if method == 'multiple' else .0025
    waccs = [discount + i * .005 for i in range(-2, 3)]
    terms = [terminal + i * step for i in range(-2, 3)]
    grid = [[item['intrinsic_value'] if (item := value(w, t)) else None for w in waccs] for t in terms]
    return {**result, 'upside': (result['intrinsic_value'] / price - 1) * 100 if price else None,
            'sensitivity': {'x_axis': [f'{w:.2%}' for w in waccs],
                            'y_axis': [f'{t:g}x' if method == 'multiple' else f'{t:.2%}' for t in terms],
                            'matrix_grid': grid}, 'assumptions': dict(ticker=ticker, currency=unit, method=method, fcf=fcf,
                            shares=shares, current_price=price, net_debt=debt, ebitda=ebitda,
                            growth_rate=growth, discount_rate=discount, terminal_rate=terminal)}


