import { useMemo } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { titleCase } from "@/lib/format";
import { ProductGrid } from "@/components/store/ProductCard";
import { ErrorState, Loading } from "@/components/store/States";

const SORT_OPTIONS = [
  ["relevance", "Featured"], ["newest", "Newest"], ["price_asc", "Price: low to high"], ["price_desc", "Price: high to low"],
];

export default function Catalogue() {
  const { category } = useParams();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") || "";
  const brands = useMemo(() => (params.get("brand") || "").split(",").filter(Boolean), [params]);
  const sort = params.get("sort") || "relevance";
  const inStock = params.get("in_stock") === "1";

  const query = { category, q: q || undefined, brand: brands.join(",") || undefined, sort,
    in_stock: inStock || undefined, limit: 60 };
  const { data, isLoading, error } = useQuery({
    queryKey: ["products", query], queryFn: () => api.get("/products", query), placeholderData: (prev) => prev,
  });
  const { data: categories = [] } = useQuery({ queryKey: ["categories"], queryFn: () => api.get("/categories") });

  const update = (changes) => {
    const next = new URLSearchParams(params);
    Object.entries(changes).forEach(([key, value]) => (value ? next.set(key, value) : next.delete(key)));
    setParams(next, { replace: true });
  };
  const toggleBrand = (brand) => {
    const next = brands.includes(brand) ? brands.filter((b) => b !== brand) : [...brands, brand];
    update({ brand: next.join(",") });
  };

  const current = categories.find((c) => c.slug === category);
  if (error) return <ErrorState error={error} />;

  return (
    <div className="container-x py-12">
      <nav aria-label="Breadcrumb" className="label">
        <Link to="/" className="hover:text-brand">Home</Link> / <Link to="/shop" className="hover:text-brand">Shop</Link>
        {current && <> / {current.name}</>}
      </nav>
      <h1 className="mt-4 text-4xl font-extrabold sm:text-5xl">
        {q ? <>Results for “{q}”</> : current?.name || "All products"}
      </h1>
      {current && <p className="mt-2 text-muted-foreground">{current.tagline}</p>}

      <div className="mt-10 grid gap-10 lg:grid-cols-12">
        <aside className="space-y-8 lg:col-span-3" aria-label="Filters">
          <div>
            <p className="label mb-3">Category</p>
            <ul className="space-y-1 text-sm">
              <li><Link to={`/shop${q ? `?q=${encodeURIComponent(q)}` : ""}`}
                className={`block py-1 hover:text-brand ${!category ? "font-semibold text-brand" : ""}`}>All</Link></li>
              {categories.filter((c) => c.product_count > 0).map((c) => (
                <li key={c.slug}>
                  <Link to={`/shop/${c.slug}`} data-testid="filter-category"
                    className={`flex justify-between py-1 hover:text-brand ${c.slug === category ? "font-semibold text-brand" : ""}`}>
                    {c.name}<span className="text-muted-foreground">{c.product_count}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
          {data?.facets.brands.length > 0 && (
            <fieldset>
              <legend className="label mb-3">Brand</legend>
              <div className="flex flex-wrap gap-2">
                {data.facets.brands.map((brand) => (
                  <button key={brand} type="button" data-testid="filter-brand" aria-pressed={brands.includes(brand)}
                    onClick={() => toggleBrand(brand)}
                    className={`border px-3 py-1.5 text-sm transition-colors ${brands.includes(brand)
                      ? "border-brand bg-brand text-white" : "border-border hover:border-ink"}`}>
                    {brand}
                  </button>
                ))}
              </div>
            </fieldset>
          )}
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={inStock} onChange={(e) => update({ in_stock: e.target.checked ? "1" : "" })}
              className="h-4 w-4 accent-[#002FA7]" />
            In stock only
          </label>
        </aside>

        <section className="lg:col-span-9" aria-live="polite">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
            <p data-testid="result-count" className="text-sm text-muted-foreground">
              {data ? `${data.total} product${data.total === 1 ? "" : "s"}` : "…"}
            </p>
            <label className="flex items-center gap-2 text-sm">
              <span className="label">Sort</span>
              <select value={sort} onChange={(e) => update({ sort: e.target.value === "relevance" ? "" : e.target.value })}
                className="field w-auto py-1.5" data-testid="sort-select">
                {SORT_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          </div>
          {isLoading && !data ? <Loading /> : data.items.length ? (
            <ProductGrid products={data.items} />
          ) : (
            <div className="border border-border p-10">
              <p className="font-display text-xl font-semibold">No products match these filters.</p>
              <p className="mt-2 text-sm text-muted-foreground">
                Try another {category ? titleCase("category") : "search"} or clear the filters.
              </p>
              <Link to="/shop" className="btn-outline mt-6">Clear filters</Link>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
