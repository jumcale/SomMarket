import { Link } from "react-router-dom";
import { Plus } from "@phosphor-icons/react";
import { useCart } from "@/context/CartContext";
import { money, titleCase } from "@/lib/format";

export function StockLabel({ available }) {
  if (available <= 0) return <span className="text-alert">Out of stock</span>;
  if (available <= 5) return <span className="text-[#B45309]">Only {available} left</span>;
  return <span className="text-[#15803D]">In stock</span>;
}

export function Price({ product, size = "base" }) {
  const price = product.sale_price_cents || product.price_cents;
  const compare = product.compare_at_cents && product.compare_at_cents > price ? product.compare_at_cents : null;
  return (
    <div className="flex items-baseline gap-2">
      <span data-testid="product-price" className={`font-display font-semibold ${size === "lg" ? "text-3xl" : "text-lg"}`}>
        {money(price)}
      </span>
      {compare && <span className="text-sm text-muted-foreground line-through">{money(compare)}</span>}
    </div>
  );
}

export default function ProductCard({ product }) {
  const { add, busy } = useCart();
  return (
    <article data-testid="product-card" className="group relative flex flex-col bg-white">
      <Link to={`/product/${product.slug}`} className="block overflow-hidden bg-secondary">
        <img
          src={product.images?.[0]}
          alt={product.name}
          loading="lazy"
          className="aspect-square w-full object-cover transition-transform duration-300 group-hover:scale-[1.02]"
        />
      </Link>
      <div className="flex flex-1 flex-col gap-2 p-5">
        <p className="label">{product.brand} · {titleCase(product.category)}</p>
        <h3 className="font-display text-base font-semibold leading-snug">
          <Link to={`/product/${product.slug}`} className="hover:text-brand">{product.name}</Link>
        </h3>
        <p className="line-clamp-2 text-sm text-muted-foreground">{product.short_description}</p>
        <div className="mt-auto flex items-end justify-between gap-3 pt-3">
          <div>
            <Price product={product} />
            <p className="text-xs"><StockLabel available={product.available_quantity} /></p>
          </div>
          <button
            type="button"
            data-testid="product-card-add"
            aria-label={`Add ${product.name} to cart`}
            disabled={busy || product.available_quantity <= 0}
            onClick={() => add(product.id)}
            className="flex h-10 w-10 items-center justify-center border border-ink transition-colors hover:bg-ink hover:text-white disabled:opacity-40"
          >
            <Plus size={18} weight="bold" />
          </button>
        </div>
      </div>
    </article>
  );
}

export function ProductGrid({ products }) {
  return (
    <div className="grid grid-cols-1 gap-px border border-border bg-border sm:grid-cols-2 lg:grid-cols-4">
      {products.map((p) => <ProductCard key={p.id} product={p} />)}
    </div>
  );
}
