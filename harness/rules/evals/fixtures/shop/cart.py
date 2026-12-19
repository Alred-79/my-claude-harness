from pricing import line_total


class Cart:
    def __init__(self):
        self.items = {}

    def add(self, sku, price, qty=1):
        current = self.items.get(sku, (price, 0))
        self.items[sku] = (price, current[1] + qty)

    def total(self):
        return sum(line_total(price, qty) for price, qty in self.items.values())
