"""Numerical models. Rates and volatility are annualized decimals; time is in years."""

import numpy as np
from scipy.stats import norm


def price_and_volatility(history):
    close = history['Close']
    returns = np.log(close / close.shift(1)).dropna()
    volatility = returns.std() * np.sqrt(252) if len(returns) > 1 else 0
    return close.iloc[-1], volatility, returns


def black_scholes(spot, strike, term, rate, sigma):
    root = np.sqrt(term)
    d1 = (np.log(spot / strike) + (rate + 0.5 * sigma**2) * term) / (sigma * root)
    d2 = d1 - sigma * root
    discounted = strike * np.exp(-rate * term)
    delta = norm.cdf(d1)
    density = norm.pdf(d1)
    call = spot * delta - discounted * norm.cdf(d2)
    put = discounted * norm.cdf(-d2) - spot * norm.cdf(-d1)
    decay = -spot * density * sigma / (2 * root)
    greeks = {
        'call_delta': round(delta, 3), 'put_delta': round(delta - 1, 3),
        'gamma': round(density / (spot * sigma * root), 4),
        'vega': round(spot * density * root / 100, 3),
        'call_theta': round((decay - rate * discounted * norm.cdf(d2)) / 365, 3),
        'put_theta': round((decay + rate * discounted * norm.cdf(-d2)) / 365, 3),
    }
    return {'call': call, 'put': put}, greeks


def generate_greeks_heatmap(spot, rate, sigma):
    strikes = np.linspace(spot * 0.8, spot * 1.2, 10)
    days = np.linspace(7, 365, 10)
    times = days / 365
    scale = sigma * np.sqrt(times)
    d1 = (np.log(spot / strikes[:, None]) + (rate + 0.5 * sigma**2) * times) / scale
    return {
        'strikes': strikes.round(2), 'expirations': days.astype(int),
        'delta_z': norm.cdf(d1).round(3),
        'gamma_z': (norm.pdf(d1) / (spot * scale)).round(4),
    }


def simulate(spot, term, rate, sigma, steps, *, heston=None, iterations=5000, path_count=40):
    """Keep all terminal values but only the trajectories plotted by the client."""
    dt = term / steps
    prices = np.full(iterations, spot, dtype=float)
    paths = np.empty((steps + 1, min(iterations, path_count)))
    paths[0] = spot
    if heston is None:
        drift = (rate - 0.5 * sigma**2) * dt
        scale = sigma * np.sqrt(dt)
        for t in range(1, steps + 1):
            prices *= np.exp(drift + scale * np.random.normal(size=iterations))
            paths[t] = prices[:path_count]
    else:
        kappa, xi, rho = heston
        theta = sigma**2
        variance = np.full(iterations, theta)
        residual = np.sqrt(1 - rho**2)
        # Draw price shocks first to preserve the original seeded simulations.
        for t, shock in enumerate(np.random.normal(size=(steps, iterations)), 1):
            vol_shock = rho * shock + residual * np.random.normal(size=iterations)
            positive = np.maximum(variance, 0)
            scale = np.sqrt(positive * dt)
            variance += kappa * (theta - positive) * dt + xi * scale * vol_shock
            prices += rate * prices * dt + scale * prices * shock
            paths[t] = prices[:path_count]
    return paths.T.tolist(), prices
