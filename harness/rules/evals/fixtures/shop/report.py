def daily_summary(orders):
    count = len(orders)
    revenue = sum(order["total"] for order in orders)
    return {"orders": count, "revenue": revenue}
