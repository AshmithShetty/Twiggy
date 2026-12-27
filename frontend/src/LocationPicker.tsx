import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { api } from "./api";

type Point = { latitude: number; longitude: number };
type LocationConfig = {
  available: boolean;
  region: string;
  web_api_key: string;
  cities: Record<string, Point>;
};
type Suggestion = { PlaceId?: string; Title: string; Address?: { Label?: string }; Position?: [number, number] };
type Place = { Position?: [number, number]; Address?: { Label?: string }; Title?: string };

const MAX_CITY_DISTANCE_KM = 60;

function withinCity(center: Point, point: Point): boolean {
  const toRadians = (degrees: number): number => degrees * Math.PI / 180;
  const latitudeDelta = toRadians(point.latitude - center.latitude);
  const longitudeDelta = toRadians(point.longitude - center.longitude);
  const halfChord = Math.sin(latitudeDelta / 2) ** 2
    + Math.cos(toRadians(center.latitude)) * Math.cos(toRadians(point.latitude)) * Math.sin(longitudeDelta / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.min(1, Math.sqrt(halfChord))) <= MAX_CITY_DISTANCE_KM;
}

async function placesRequest<T>(config: LocationConfig, path: string, body?: unknown): Promise<T> {
  const url = new URL(`https://places.geo.${config.region}.amazonaws.com/v2/${path}`);
  url.searchParams.set("key", config.web_api_key);
  const response = await fetch(url, body === undefined ? undefined : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error("Amazon Location could not look up this address. Try another search or place the pin.");
  return response.json() as Promise<T>;
}

export type SelectedLocation = Point & { address: string };

export function LocationPicker({
  city,
  latitude,
  longitude,
  onSelect,
}: {
  city: string;
  latitude: number | null;
  longitude: number | null;
  onSelect: (location: SelectedLocation) => void;
}): JSX.Element {
  const [config, setConfig] = useState<LocationConfig | null>(null);
  const [search, setSearch] = useState("");
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const markerRef = useRef<maplibregl.Marker | null>(null);
  const searchGeneration = useRef(0);
  const selectRef = useRef(onSelect);
  const pickRef = useRef<(point: Point) => Promise<void>>(async () => {});
  selectRef.current = onSelect;
  pickRef.current = pickPoint;

  useEffect(() => {
    let active = true;
    void api<LocationConfig>("/api/location/config")
      .then((result) => { if (active) setConfig(result); })
      .catch(() => { if (active) setMessage("Location service is unavailable. You can still enter an address manually."); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    setSearch("");
    setSuggestions([]);
    setMessage("");
  }, [city]);

  useEffect(() => {
    if (!config?.available || !containerRef.current || !config.cities[city]) return;
    const center = config.cities[city];
    const style = `https://maps.geo.${config.region}.amazonaws.com/v2/styles/Standard/descriptor?key=${encodeURIComponent(config.web_api_key)}`;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style,
      center: [center.longitude, center.latitude],
      zoom: 11,
    });
    mapRef.current = map;
    map.addControl(new maplibregl.NavigationControl(), "top-right");
    map.on("error", () => setMessage("The map could not load. Check the AWS key and allowed website referrers."));

    map.on("click", (event) => void pickRef.current({ latitude: event.lngLat.lat, longitude: event.lngLat.lng }));
    const initialPoint = latitude !== null && longitude !== null ? { latitude, longitude } : null;
    if (initialPoint && withinCity(center, initialPoint)) {
      const marker = new maplibregl.Marker({ draggable: true }).setLngLat([longitude!, latitude!]).addTo(map);
      marker.on("dragend", () => {
        const coordinate = marker.getLngLat();
        void pickRef.current({ latitude: coordinate.lat, longitude: coordinate.lng });
      });
      markerRef.current = marker;
      map.setCenter([longitude!, latitude!]);
      map.setZoom(14);
    }
    return () => {
      markerRef.current = null;
      mapRef.current = null;
      map.remove();
    };
    // Map instances are recreated when the city changes; point updates move the marker below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config, city]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || latitude === null || longitude === null) {
      markerRef.current?.remove();
      markerRef.current = null;
      return;
    }
    if (markerRef.current) markerRef.current.setLngLat([longitude, latitude]);
    else {
      const marker = new maplibregl.Marker({ draggable: true }).setLngLat([longitude, latitude]).addTo(map);
      marker.on("dragend", () => {
        const coordinate = marker.getLngLat();
        void pickRef.current({ latitude: coordinate.lat, longitude: coordinate.lng });
      });
      markerRef.current = marker;
    }
    map.flyTo({ center: [longitude, latitude], zoom: Math.max(map.getZoom(), 14) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [latitude, longitude, config, city]);

  async function pickPoint(point: Point): Promise<void> {
    if (!config?.available || !config.cities[city]) return;
    if (!withinCity(config.cities[city], point)) {
      setMessage(`Choose a location within the ${city} delivery area.`);
      if (latitude !== null && longitude !== null) markerRef.current?.setLngLat([longitude, latitude]);
      return;
    }
    setLoading(true);
    setMessage("");
    try {
      const result = await placesRequest<{ ResultItems: Place[] }>(config, "reverse-geocode", {
        QueryPosition: [point.longitude, point.latitude], MaxResults: 1,
      });
      selectRef.current({ ...point, address: result.ResultItems?.[0]?.Address?.Label || result.ResultItems?.[0]?.Title || `${city} pinned location` });
    } catch {
      selectRef.current({ ...point, address: `${city} pinned location` });
      setMessage("Address lookup failed. Add your flat and landmark before saving.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!config?.available || search.trim().length < 3) {
      setSuggestions([]);
      return;
    }
    let active = true;
    const generation = searchGeneration.current;
    const timer = window.setTimeout(() => {
      void placesRequest<{ ResultItems: Suggestion[] }>(config, "autocomplete", {
        QueryText: search.trim(),
        BiasPosition: [config.cities[city].longitude, config.cities[city].latitude],
        Filter: { IncludeCountries: ["IND"] },
      }).then((result) => {
        if (active && searchGeneration.current === generation) setSuggestions(result.ResultItems?.slice(0, 5) ?? []);
      }).catch(() => {
        if (active) setMessage("Address search failed. You can still choose a pin on the map.");
      });
    }, 350);
    return () => { active = false; window.clearTimeout(timer); };
  }, [config, city, search]);

  async function selectSuggestion(suggestion: Suggestion): Promise<void> {
    if (!config) return;
    setLoading(true);
    setMessage("");
    try {
      const place = suggestion.Position ? suggestion : await placesRequest<Place>(config, `place/${encodeURIComponent(suggestion.PlaceId || "")}`);
      if (!place.Position || place.Position.length !== 2) throw new Error("This address has no map position. Try another result.");
      const point = { longitude: place.Position[0], latitude: place.Position[1] };
      if (!withinCity(config.cities[city], point)) throw new Error(`Choose an address within the ${city} delivery area.`);
      selectRef.current({ ...point, address: place.Address?.Label || suggestion.Address?.Label || place.Title || suggestion.Title });
      setSearch("");
      setSuggestions([]);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not select this address.");
    } finally {
      setLoading(false);
    }
  }

  async function searchAddress(): Promise<void> {
    if (!config?.available || search.trim().length < 3) return;
    searchGeneration.current += 1;
    setLoading(true);
    setMessage("");
    try {
      const result = await placesRequest<{ ResultItems: Suggestion[] }>(config, "search-text", {
        QueryText: search.trim(),
        BiasPosition: [config.cities[city].longitude, config.cities[city].latitude],
        Filter: { IncludeCountries: ["IND"] },
        MaxResults: 5,
      });
      const items = result.ResultItems || [];
      setSuggestions(items);
      if (!items.length) setMessage("No matching address was found. Try a different search or place a pin.");
    } catch {
      setMessage("Address search failed. You can still choose a pin on the map.");
    } finally {
      setLoading(false);
    }
  }

  function useCurrentLocation(): void {
    if (!navigator.geolocation) {
      setMessage("Browser location is unavailable. Search or choose a pin instead.");
      return;
    }
    setLoading(true);
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => void pickPoint({ latitude: coords.latitude, longitude: coords.longitude }).finally(() => setLoading(false)),
      () => { setLoading(false); setMessage("Location permission was denied. Search or choose a pin instead."); },
      { enableHighAccuracy: true, timeout: 10000 },
    );
  }

  if (!config?.available) return <p className="location-help">{message || "Map setup is pending. Enter your delivery address below."}</p>;

  return (
    <div className="location-picker">
      <div className="location-search">
        <div className="location-search-row"><input
          aria-label={`Search an address in ${city}`}
          autoComplete="off"
          placeholder={`Search an address in ${city}`}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); void searchAddress(); } }}
        /><button type="button" onClick={() => void searchAddress()} disabled={loading || search.trim().length < 3}>Search</button></div>
        {suggestions.length > 0 && <div className="location-results" role="listbox" aria-label="Address suggestions">
          {suggestions.map((suggestion, index) => <button type="button" role="option" aria-selected="false" key={suggestion.PlaceId || `${suggestion.Title}-${index}`} onClick={() => void selectSuggestion(suggestion)}>{suggestion.Address?.Label || suggestion.Title}</button>)}
        </div>}
      </div>
      <div ref={containerRef} className="location-map" aria-label={`${city} delivery map`} />
      <div className="location-picker-footer">
        <span>Search an address, click the map, or drag the pin.</span>
        <button type="button" className="text-button" onClick={useCurrentLocation} disabled={loading}>Use my location</button>
      </div>
      {latitude !== null && longitude !== null && <p className="location-selected">Delivery pin set: {latitude.toFixed(5)}, {longitude.toFixed(5)}</p>}
      {message && <p className="location-message" role="status">{message}</p>}
    </div>
  );
}
