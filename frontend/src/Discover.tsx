import { FormEvent, useEffect, useMemo, useState } from "react";
import { ArrowLeft, ArrowRight, ChefHat, Clock3, Compass, LoaderCircle, MapPin, Plus, Search, ShieldCheck, SlidersHorizontal, Sparkles, Star, Utensils } from "lucide-react";
import { api } from "./api";
import { SelectField } from "./SelectField";

export type DiscoverDish = {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  rating: number;
  eta_minutes: number;
  restaurant_is_open: boolean;
};

type Restaurant = {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  is_open: boolean;
  eta_minutes: number | null;
  distance_km: number;
};

type SearchResult = { restaurants: Restaurant[]; dishes: DiscoverDish[]; count: number };
type MenuResult = { restaurant: Restaurant; dishes: DiscoverDish[] };
type Profile = { city: string; diet: string; allergens: string[]; budget: number; address: string };

const CUISINES = ["All", "South Indian", "North Indian", "Chinese", "Healthy", "Desserts"];

function money(value: number): string {
  return `₹${value.toLocaleString("en-IN")}`;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Could not load the menu. Please try again.";
}

function DishCard({ dish, busy, onAdd }: { dish: DiscoverDish; busy: boolean; onAdd: (dish: DiscoverDish) => Promise<void> }): JSX.Element {
  const [adding, setAdding] = useState(false);
  const add = async (): Promise<void> => {
    setAdding(true);
    try {
      await onAdd(dish);
    } finally {
      setAdding(false);
    }
  };
  return <article className="discover-dish-card">
    <div className="discover-dish-symbol"><Utensils size={24} /></div>
    <div className="discover-dish-body">
      <div className="discover-dish-top"><span className={`food-type-dot ${dish.veg_type}`} aria-label={dish.veg_type} /><span>{dish.veg_type === "nonveg" ? "Non-vegetarian" : dish.veg_type === "egg" ? "Contains egg" : dish.jain_friendly ? "Jain-friendly" : "Vegetarian"}</span><span><Star size={12} /> {dish.rating.toFixed(1)}</span></div>
      <h3>{dish.name}</h3>
      <p>{dish.restaurant_name}</p>
      <div className="discover-dish-facts"><span><Clock3 size={13} /> {dish.eta_minutes} min</span><span>Spice {dish.spice_level}/5</span></div>
      <small>Allergens: {dish.allergens.length ? dish.allergens.join(", ") : "none listed"}</small>
      <div className="discover-dish-bottom"><strong>{money(dish.price)}</strong><button type="button" className="secondary-button" onClick={() => void add()} disabled={busy || adding || !dish.restaurant_is_open}>{adding ? <LoaderCircle className="spin" size={14} /> : <Plus size={14} />} {dish.restaurant_is_open ? "Add to cart" : "Closed"}</button></div>
    </div>
  </article>;
}

export function Discover({ profile, sessionId, cartCount, cartSubtotal, busy, undoAvailable, onUndo, onAdd, onReviewCart, onAskGenie, onChangeLocation }: {
  profile: Profile;
  sessionId: string | null;
  cartCount: number;
  cartSubtotal: number;
  busy: boolean;
  undoAvailable: boolean;
  onUndo: () => void;
  onAdd: (dish: DiscoverDish) => Promise<void>;
  onReviewCart: () => void;
  onAskGenie: () => void;
  onChangeLocation: () => void;
}): JSX.Element {
  const [queryInput, setQueryInput] = useState("");
  const [query, setQuery] = useState("");
  const [cuisine, setCuisine] = useState("All");
  const [vegOnly, setVegOnly] = useState(false);
  const [jainOnly, setJainOnly] = useState(false);
  const [maxPrice, setMaxPrice] = useState(String(profile.budget));
  const [debouncedMaxPrice, setDebouncedMaxPrice] = useState(String(profile.budget));
  const [minRating, setMinRating] = useState("");
  const [maxEta, setMaxEta] = useState("");
  const [maxSpice, setMaxSpice] = useState("");
  const [openOnly, setOpenOnly] = useState(true);
  const [results, setResults] = useState<SearchResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [menu, setMenu] = useState<MenuResult | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);
  const [menuError, setMenuError] = useState("");
  const [visibleCount, setVisibleCount] = useState(12);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => setMaxPrice(String(profile.budget)), [profile.budget]);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedMaxPrice(maxPrice), 300);
    return () => window.clearTimeout(timer);
  }, [maxPrice]);
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ query, open_only: String(openOnly) });
    if (sessionId) params.set("session_id", sessionId);
    if (cuisine !== "All") params.set("cuisine", cuisine);
    if (vegOnly) params.set("veg_only", "true");
    if (jainOnly) params.set("jain_only", "true");
    if (debouncedMaxPrice && Number(debouncedMaxPrice) > 0) params.set("max_price", debouncedMaxPrice);
    if (minRating) params.set("min_rating", minRating);
    if (maxEta) params.set("max_eta", maxEta);
    if (maxSpice) params.set("max_spice", maxSpice);
    setLoading(true);
    setError("");
    setVisibleCount(12);
    void api<SearchResult>(`/api/restaurants/search?${params.toString()}`, { signal: controller.signal })
      .then((data) => { if (!controller.signal.aborted) setResults(data); })
      .catch((caught) => { if (!controller.signal.aborted) setError(errorMessage(caught)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [profile.city, profile.diet, profile.allergens, sessionId, query, cuisine, vegOnly, jainOnly, debouncedMaxPrice, minRating, maxEta, maxSpice, openOnly, refreshKey]);

  useEffect(() => { setMenu(null); }, [profile.city, sessionId]);

  const openMenu = async (restaurant: Restaurant): Promise<void> => {
    setMenuLoading(true);
    setMenuError("");
    try {
      const params = new URLSearchParams();
      if (sessionId) params.set("session_id", sessionId);
      const suffix = params.size ? `?${params.toString()}` : "";
      setMenu(await api<MenuResult>(`/api/restaurants/${restaurant.id}/menu${suffix}`));
    } catch (caught) {
      setMenuError(errorMessage(caught));
    } finally {
      setMenuLoading(false);
    }
  };

  const menuDishes = useMemo(() => (menu?.dishes ?? []).filter((dish) => {
    if (maxPrice && dish.price > Number(maxPrice)) return false;
    if (maxEta && dish.eta_minutes > Number(maxEta)) return false;
    if (maxSpice && dish.spice_level > Number(maxSpice)) return false;
    if (vegOnly && dish.veg_type !== "veg") return false;
    if (jainOnly && !dish.jain_friendly) return false;
    return true;
  }), [menu, maxPrice, maxEta, maxSpice, vegOnly, jainOnly]);

  const applySearch = (event: FormEvent): void => {
    event.preventDefault();
    setMenu(null);
    setQuery(queryInput.trim());
  };

  return <section className="discover-page">
    <div className="discover-hero">
      <div><div className="eyebrow"><Compass size={14} /> DISCOVER FOOD</div><h1>Find your next favourite.</h1><p>Browse dishes and restaurants in {profile.city}. Your food preferences stay applied.</p><button className="discover-location" type="button" onClick={onChangeLocation}><MapPin size={15} /> {profile.address || profile.city} <ArrowRight size={14} /></button></div>
      <button className="discover-genie-cta" type="button" onClick={onAskGenie}><Sparkles size={19} /><span><b>Need a hand choosing?</b><small>Ask Genie to narrow it down</small></span><ArrowRight size={17} /></button>
    </div>

    <form className="discover-search" onSubmit={applySearch}><Search size={18} /><input value={queryInput} onChange={(event) => setQueryInput(event.target.value)} placeholder="Search dishes, restaurants, or cuisines" aria-label="Search food" /><button className="primary-button" type="submit">Search</button></form>
    <div className="discover-cuisines" aria-label="Cuisine filters">{CUISINES.map((item) => <button type="button" key={item} className={cuisine === item ? "selected" : ""} onClick={() => { setCuisine(item); setMenu(null); }}>{item}</button>)}</div>
    <div className="discover-filters">
      <span><SlidersHorizontal size={15} /> Filters</span>
      <label>Max dish price <input type="number" min="1" max="100000" value={maxPrice} onChange={(event) => setMaxPrice(event.target.value)} /></label>
      <SelectField label="Rating" value={minRating} onChange={setMinRating} options={[{ value: "", label: "Any" }, { value: "4", label: "4.0+" }, { value: "4.5", label: "4.5+" }]} />
      <SelectField label="ETA" value={maxEta} onChange={setMaxEta} options={[{ value: "", label: "Any" }, { value: "30", label: "Up to 30 min" }, { value: "45", label: "Up to 45 min" }, { value: "60", label: "Up to 60 min" }]} />
      <SelectField label="Spice" value={maxSpice} onChange={setMaxSpice} options={[{ value: "", label: "Any" }, { value: "1", label: "Mild" }, { value: "2", label: "Up to 2/5" }, { value: "3", label: "Up to 3/5" }, { value: "5", label: "Any spice" }]} />
      <label className="discover-check"><input type="checkbox" checked={vegOnly} onChange={(event) => setVegOnly(event.target.checked)} /> Veg only</label>
      <label className="discover-check"><input type="checkbox" checked={jainOnly} onChange={(event) => setJainOnly(event.target.checked)} /> Jain-friendly</label>
      <label className="discover-check"><input type="checkbox" checked={openOnly} onChange={(event) => setOpenOnly(event.target.checked)} /> Open now</label>
    </div>
    <div className="discover-safety"><ShieldCheck size={16} /> Showing food compatible with your {profile.diet} profile{profile.allergens.length ? ` and excluding ${profile.allergens.join(", ")}` : ""}{sessionId ? " plus your active chat restrictions" : ""}. Restrictions are checked again when you add an item.</div>

    {menu ? <div className="discover-menu-view"><button type="button" className="text-button" onClick={() => setMenu(null)}><ArrowLeft size={15} /> Back to restaurants</button><div className="discover-section-title"><div><div className="eyebrow">RESTAURANT MENU</div><h2>{menu.restaurant.name}</h2><p>{menu.restaurant.cuisine} · {menu.restaurant.rating.toFixed(1)} rating · {menu.restaurant.eta_minutes ?? "--"} min ETA</p></div><span className={menu.restaurant.is_open ? "discover-open" : "discover-closed"}>{menu.restaurant.is_open ? "Open now" : "Closed"}</span></div>{menuDishes.length ? <div className="discover-dish-grid">{menuDishes.map((dish) => <DishCard key={dish.id} dish={dish} busy={busy} onAdd={onAdd} />)}</div> : <div className="discover-empty">No dishes on this menu meet the selected filters. Adjust a filter to see more.</div>}</div> : <>
      <div className="discover-section-title"><div><div className="eyebrow">MATCHING YOUR PREFERENCES</div><h2>{query ? `Results for “${query}”` : "Popular dishes"}</h2><p>{loading ? "Searching available menus..." : `${results?.dishes.length ?? 0} matching dishes in ${profile.city}`}</p></div></div>
      {error && <div className="discover-error" role="alert">{error} <button type="button" className="text-button" onClick={() => setRefreshKey((current) => current + 1)}>Try again</button></div>}
      {loading && <div className="discover-loading"><LoaderCircle className="spin" size={20} /> Searching menus</div>}
      {!loading && !error && results && <>{results.dishes.length ? <div className="discover-dish-grid">{results.dishes.slice(0, visibleCount).map((dish) => <DishCard key={dish.id} dish={dish} busy={busy} onAdd={onAdd} />)}</div> : <div className="discover-empty">No dishes match these filters. Try a different cuisine, price, or ETA.</div>}{results.dishes.length > visibleCount && <button type="button" className="secondary-button discover-more" onClick={() => setVisibleCount((current) => current + 12)}>Show more dishes</button>}
        <div className="discover-section-title discover-restaurants-title"><div><div className="eyebrow">EXPLORE THE MENU</div><h2>Restaurants in {profile.city}</h2><p>{results.count} restaurants match your search</p></div></div>
        {results.restaurants.length ? <div className="discover-restaurant-grid">{results.restaurants.map((restaurant) => <button type="button" className="discover-restaurant-card" key={restaurant.id} onClick={() => void openMenu(restaurant)} disabled={menuLoading}><div className="discover-restaurant-symbol"><ChefHat size={22} /></div><div className="discover-restaurant-info"><strong>{restaurant.name}</strong><span>{restaurant.cuisine}</span><div><span><Star size={13} /> {restaurant.rating.toFixed(1)}</span><span><Clock3 size={13} /> {restaurant.eta_minutes ?? "--"} min</span><span>{restaurant.distance_km.toFixed(1)} km</span></div></div><ArrowRight size={17} /></button>)}</div> : <div className="discover-empty">No restaurants match the selected filters.</div>}
      </>}
    </>}
    {menuError && <div className="discover-error" role="alert">{menuError}</div>}
    {menuLoading && <div className="discover-loading"><LoaderCircle className="spin" size={20} /> Opening menu</div>}
    {cartCount > 0 && <div className="discover-cart-shortcut"><div><b>{cartCount} item{cartCount === 1 ? "" : "s"} in cart</b><span>{money(cartSubtotal)} subtotal</span></div><div className="discover-cart-actions">{undoAvailable && <button type="button" className="discover-undo" onClick={onUndo} disabled={busy}>Undo</button>}<button type="button" className="primary-button" onClick={onReviewCart} disabled={busy}>Review cart <ArrowRight size={15} /></button></div></div>}
  </section>;
}
