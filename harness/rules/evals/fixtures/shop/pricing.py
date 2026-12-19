TAX_RATE = 0.08


def line_total(price, qty):
    return price * qty


def with_tax(amount):
    return amount * (1 + TAX_RATE)
