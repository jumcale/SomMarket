import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle, ShieldCheck, Truck } from "@phosphor-icons/react";
import { api } from "@/lib/api";
import { titleCase } from "@/lib/format";
import { useCart } from "@/context/CartContext";
import { Price, ProductGrid, StockLabel } from "@/components/store/ProductCard";
import { ErrorState, Loading } from "@/components/store/States";

export default function Product() {
  const { slug } = useParams();
  const { add, busy } = useCart();
  const [image, setImage] = useState(0);
  const [quantity, setQuantity] = useState(1);
  const { data, isLoading, error } = useQuery({
    queryKey: ["product", slug], queryFn: () => api.get(`/products/${slug}`),
  });

  if (isLoading) return <Loading />;
  if (error) return <ErrorState error={error} title={error.status === 404 ? "Product not found" : undefined} />;

  const { product } = data;
  const soldOut = product.available_quantity <= 0;
  const maxQty = Math.min(25, product.available_quantity);
  const addToCart = () => add(product.id, quantity);

  return (
    <div className="pb-24 lg:pb-0">
      <div className="container-x pt-10">
        <nav aria-label="Breadcrumb" className="label">
          <Link to="/shop" className="hover:text-brand">Shop</Link> /{" "}
          <Link to={`/shop/${product.category}`} className="hover:text-brand">{titleCase(product.category)}</Link>
        </nav>
      </div>

      <div className="container-x mt-6 grid gap-10 lg:grid-cols-12">
        <div className="lg:sticky lg:top-24 lg:col-span-7 lg:self-start">
          <div className="border border-border bg-secondary">
            <img src={product.images[image]} alt={product.name}
              className="aspect-square max-h-[80vh] w-full object-cover" data-testid="product-image" />
          </div>
          {product.images.length > 1 && (
            <div className="mt-3 flex gap-3">
              {product.images.map((src, i) => (
                <button key={src} type="button" onClick={() => setImage(i)} aria-label={`Show image ${i + 1}`}
                  className={`h-20 w-20 border ${i === image ? "border-brand ring-1 ring-brand" : "border-border"}`}>
                  <img src={src} alt="" className="h-full w-full object-cover" />
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-5">
          <p className="label">{product.brand} · SKU {product.sku}</p>
          <h1 className="mt-3 text-3xl font-extrabold sm:text-4xl">{product.name}</h1>
          <p className="mt-4 text-muted-foreground">{product.short_description}</p>
          <div className="mt-6"><Price product={product} size="lg" /></div>
          <p className="mt-1 text-sm"><StockLabel available={product.available_quantity} /></p>

          <div className="mt-8 hidden items-stretch gap-3 lg:flex">
            <label className="sr-only" htmlFor="qty">Quantity</label>
            <select id="qty" value={quantity} onChange={(e) => setQuantity(Number(e.target.value))}
              disabled={soldOut} className="field w-24" data-testid="product-quantity">
              {Array.from({ length: Math.max(1, maxQty) }, (_, i) => i + 1).map((n) => <option key={n}>{n}</option>)}
            </select>
            <button type="button" data-testid="add-to-cart" onClick={addToCart} disabled={busy || soldOut}
              className="btn-primary flex-1">
              {soldOut ? "Out of stock" : "Add to cart"}
            </button>
          </div>

          <ul className="mt-8 divide-y divide-border border-y border-border text-sm">
            <li className="flex gap-3 py-4"><Truck size={20} className="text-brand" aria-hidden />
              Delivery in Hargeisa in 1–2 days; couriers to other towns in 2–5 days.</li>
            <li className="flex gap-3 py-4"><ShieldCheck size={20} className="text-brand" aria-hidden />{product.warranty}</li>
          </ul>

          {Object.keys(product.specifications || {}).length > 0 && (
            <section className="mt-10">
              <h2 className="text-xl font-bold">Specifications</h2>
              <dl className="mt-4 divide-y divide-border border-y border-border text-sm">
                {Object.entries(product.specifications).map(([key, value]) => (
                  <div key={key} className="grid grid-cols-5 gap-4 py-3">
                    <dt className="col-span-2 text-muted-foreground">{key}</dt>
                    <dd className="col-span-3">{String(value)}</dd>
                  </div>
                ))}
              </dl>
            </section>
          )}
          {product.includes?.length > 0 && (
            <section className="mt-10">
              <h2 className="text-xl font-bold">In the box</h2>
              <ul className="mt-4 space-y-2 text-sm">
                {product.includes.map((item) => (
                  <li key={item} className="flex gap-2"><CheckCircle size={18} className="text-brand" aria-hidden />{item}</li>
                ))}
              </ul>
            </section>
          )}
          <section className="mt-10">
            <h2 className="text-xl font-bold">Compatibility</h2>
            <p className="mt-3 text-sm text-muted-foreground">{product.compatibility}</p>
          </section>
        </div>
      </div>

      {data.frequently_bought_together.length > 0 && (
        <section className="container-x pt-20">
          <p className="label">Pairs well with</p>
          <h2 className="mt-2 text-2xl font-bold sm:text-3xl">Frequently bought together</h2>
          <div className="mt-8"><ProductGrid products={data.frequently_bought_together} /></div>
        </section>
      )}
      {data.related.length > 0 && (
        <section className="container-x pt-20">
          <h2 className="text-2xl font-bold sm:text-3xl">More in {titleCase(product.category)}</h2>
          <div className="mt-8"><ProductGrid products={data.related} /></div>
        </section>
      )}

      <div className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-white p-4 lg:hidden">
        <button type="button" data-testid="add-to-cart-mobile" onClick={addToCart} disabled={busy || soldOut}
          className="btn-primary w-full">
          {soldOut ? "Out of stock" : "Add to cart"}
        </button>
      </div>
    </div>
  );
}
