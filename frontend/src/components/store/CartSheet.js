import { Link, useNavigate } from "react-router-dom";
import { Minus, Plus, Trash, Truck } from "@phosphor-icons/react";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";
import { useCart } from "@/context/CartContext";
import { money } from "@/lib/format";

export function FreeShippingMeter({ subtotal, threshold }) {
  const remaining = Math.max(0, threshold - subtotal);
  const progress = Math.min(100, (subtotal / threshold) * 100);
  return (
    <div className="border border-border p-4 text-sm">
      <p className="flex items-center gap-2">
        <Truck size={16} aria-hidden />
        {remaining > 0
          ? <>Add <strong>{money(remaining)}</strong> for free local delivery</>
          : <>You qualify for <strong>free local delivery</strong></>}
      </p>
      <div className="mt-2 h-1 bg-secondary">
        <div className="h-1 bg-brand transition-[width] duration-300" style={{ width: `${progress}%` }} />
      </div>
    </div>
  );
}

export function QuantityStepper({ line, onChange, disabled }) {
  return (
    <div className="inline-flex items-center border border-border">
      <button type="button" aria-label="Decrease quantity" disabled={disabled}
        onClick={() => onChange(line.quantity - 1)} className="p-2 hover:bg-secondary">
        <Minus size={14} />
      </button>
      <span data-testid="cart-line-quantity" className="w-8 text-center text-sm">{line.quantity}</span>
      <button type="button" aria-label="Increase quantity"
        disabled={disabled || line.quantity >= line.available_quantity}
        onClick={() => onChange(line.quantity + 1)} className="p-2 hover:bg-secondary disabled:opacity-40">
        <Plus size={14} />
      </button>
    </div>
  );
}

export default function CartSheet() {
  const { cart, open, setOpen, update, busy } = useCart();
  const navigate = useNavigate();
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetContent data-testid="cart-sheet" className="flex w-full flex-col gap-0 rounded-none p-0 sm:max-w-md">
        <SheetHeader className="border-b p-6 text-left">
          <SheetTitle className="font-display text-xl">Your cart</SheetTitle>
          <SheetDescription>{cart.item_count} item{cart.item_count === 1 ? "" : "s"}</SheetDescription>
        </SheetHeader>
        {cart.lines.length === 0 ? (
          <div className="flex flex-1 flex-col items-start justify-center gap-4 p-6">
            <p className="text-muted-foreground">Your cart is empty.</p>
            <button type="button" className="btn-outline" onClick={() => { setOpen(false); navigate("/shop"); }}>
              Browse products
            </button>
          </div>
        ) : (
          <>
            <ul className="flex-1 divide-y overflow-y-auto">
              {cart.lines.map((line) => (
                <li key={line.product_id} data-testid="cart-line" className="flex gap-4 p-6">
                  <img src={line.image} alt="" className="h-20 w-20 shrink-0 bg-secondary object-cover" />
                  <div className="flex flex-1 flex-col gap-2">
                    <Link to={`/product/${line.slug}`} onClick={() => setOpen(false)}
                      className="text-sm font-medium leading-snug hover:text-brand">{line.name}</Link>
                    <span className="text-sm text-muted-foreground">{money(line.unit_price_cents)}</span>
                    <div className="flex items-center justify-between">
                      <QuantityStepper line={line} disabled={busy}
                        onChange={(q) => update(line.product_id, q)} />
                      <button type="button" aria-label={`Remove ${line.name}`} onClick={() => update(line.product_id, 0)}
                        className="p-2 text-muted-foreground hover:text-alert">
                        <Trash size={16} />
                      </button>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
            <div className="space-y-4 border-t p-6">
              <FreeShippingMeter subtotal={cart.subtotal_cents} threshold={cart.free_shipping_threshold_cents} />
              <div className="flex items-baseline justify-between">
                <span className="label">Subtotal</span>
                <span data-testid="cart-subtotal" className="font-display text-xl font-semibold">{money(cart.subtotal_cents)}</span>
              </div>
              <button type="button" data-testid="cart-checkout" className="btn-primary w-full"
                onClick={() => { setOpen(false); navigate("/checkout"); }}>
                Checkout
              </button>
              <p className="text-xs text-muted-foreground">Shipping and payment method are chosen at checkout.</p>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
