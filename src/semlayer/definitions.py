"""The company's written definitions, word for word from data-analyst-agent.

Only the "agent with definitions" build receives this text.
"""

WRITTEN = """Definitions and known problems in the data:
- raw_orders can hold several loads of one order. Keep only the row with the latest loaded_at.
- Exclude customers where is_test is true, everywhere, including their orders and tickets.
- Country is spelled several ways: US and USA mean United States, DE Germany, UK United Kingdom, \
JP Japan. Report full names.
- unit_price_cents is in the order's currency. Convert to US dollars with raw_fx_rates for the \
month of the order. cost_cents is already in US dollars.
- Revenue counts completed orders only. Profit is revenue minus cost on completed orders.
- Average order value is revenue divided by the number of completed orders.
- An order's status can be completed, cancelled or refunded in its latest load."""
