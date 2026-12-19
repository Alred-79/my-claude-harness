class Inventory:
    def __init__(self, stock=None):
        self.stock = dict(stock or {})

    def take(self, sku, qty):
        self.stock[sku] = self.stock.get(sku, 0) - qty

    def level(self, sku):
        return self.stock.get(sku, 0)
