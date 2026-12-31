import type {
  AnalystsResponse,
  DcaPlanResponse,
  DcaSettings,
  FairValueResponse,
  FundamentalsResponse,
  FxRateResponse,
  OpportunityRadarResponse,
  PeerOverridesResponse,
  PeersComparisonResponse,
  PortfolioBackupPayload,
  PortfolioDashboardResponse,
  PortfolioPerformanceResponse,
  PortfolioPositionItem,
  PortfolioRestoreResponse,
  PortfolioSellResponse,
  PriceHistoryResponse,
  ProjectionDefaultsResponse,
  ProjectionRequest,
  ProjectionResponse,
  ScoreHistoryResponse,
  ScreenerQueryParams,
  ScreenerResponse,
  SearchResponse,
  SeedStatusResponse,
  SegmentsResponse,
  StockNewsResponse,
  StockOverviewResponse,
  SurprisesResponse,
  SystemStatusResponse,
  TickerPortfolioActivityResponse,
  WatchlistItemEnriched,
  WatchlistResponse,
} from "./types";

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
const REQUEST_TIMEOUT_MS = 90_000;
const COLD_START_THRESHOLD_MS = 6_000;
const RETRY_DELAY_MS = 2_500;

type WakeupListener = (waking: boolean) => void;
const wakeupListeners = new Set<WakeupListener>();
let slowRequestCount = 0;

type PinListener = (required: boolean) => void;
const pinListeners = new Set<PinListener>();

function notifyWakeup() {
  const waking = slowRequestCount > 0;
  for (const listener of wakeupListeners) {
    listener(waking);
  }
}

export function subscribeBackendWakeup(listener: WakeupListener): () => void {
  wakeupListeners.add(listener);
  listener(slowRequestCount > 0);
  return () => {
    wakeupListeners.delete(listener);
  };
}

export function subscribePinRequired(listener: PinListener): () => void {
  pinListeners.add(listener);
  return () => {
    pinListeners.delete(listener);
  };
}

export function setStoredAppPin(pin: string) {
  if (typeof window !== "undefined") {
    if (pin.trim()) {
      window.localStorage.setItem("finscope_pin", pin.trim());
    } else {
      window.localStorage.removeItem("finscope_pin");
    }
  }
}

export async function verifyAppPin(pin: string): Promise<boolean> {
  const cleaned = pin.trim();
  if (!cleaned) return false;
  try {
    const res = await fetch(`${API_BASE}/api/auth/verify`, {
      method: "GET",
      headers: { "X-App-Pin": cleaned },
      cache: "no-store",
    });
    return res.ok;
  } catch {
    return false;
  }
}

function getAppPin(): string {
  if (process.env.NEXT_PUBLIC_APP_PIN) {
    return process.env.NEXT_PUBLIC_APP_PIN;
  }
  if (typeof window !== "undefined") {
    return window.localStorage.getItem("finscope_pin") || "";
  }
  return "";
}

async function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

const memoryGetCache = new Map<string, { data: unknown; ts: number }>();
const inFlightGets = new Map<string, Promise<unknown>>();
const SS_PREFIX = "finscope_ss_";
const SS_TTL_MS = 600_000;

export function clearApiCache(prefix?: string) {
  if (!prefix) {
    memoryGetCache.clear();
    if (typeof window !== "undefined") {
      try {
        for (let i = window.sessionStorage.length - 1; i >= 0; i--) {
          const k = window.sessionStorage.key(i);
          if (k && k.startsWith(SS_PREFIX)) {
            window.sessionStorage.removeItem(k);
          }
        }
      } catch {
        // ignore storage errors
      }
    }
    return;
  }
  for (const key of Array.from(memoryGetCache.keys())) {
    if (key.startsWith(prefix)) {
      memoryGetCache.delete(key);
    }
  }
  if (typeof window !== "undefined") {
    try {
      for (let i = window.sessionStorage.length - 1; i >= 0; i--) {
        const k = window.sessionStorage.key(i);
        if (k && k.startsWith(SS_PREFIX + prefix)) {
          window.sessionStorage.removeItem(k);
        }
      }
    } catch {
      // ignore storage errors
    }
  }
}

function isSessionPersistedPath(path: string): boolean {
  const clean = path.split("?")[0];
  return (
    clean === "/api/screener" ||
    clean === "/api/portfolio/radar" ||
    clean === "/api/portfolio" ||
    clean === "/api/portfolio/performance" ||
    clean === "/api/watchlist" ||
    /^\/api\/stocks\/[^/]+\/overview$/.test(clean)
  );
}

function readSessionCache<T>(path: string): T | null {
  if (typeof window === "undefined" || !isSessionPersistedPath(path)) return null;
  try {
    const raw = window.sessionStorage.getItem(SS_PREFIX + path);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { data: T; ts: number };
    if (parsed && Date.now() - parsed.ts < SS_TTL_MS) {
      return parsed.data;
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

function writeSessionCache(path: string, data: unknown) {
  if (typeof window === "undefined" || !isSessionPersistedPath(path)) return;
  try {
    window.sessionStorage.setItem(
      SS_PREFIX + path,
      JSON.stringify({ data, ts: Date.now() })
    );
  } catch {
    // ignore quota errors
  }
}

function isReadOnlyPost(path: string, init?: RequestInit): boolean {
  const clean = path.split("?")[0];
  if (clean === "/api/portfolio/projections") return true;
  if (/^\/api\/stocks\/[^/]+\/fair-value$/.test(clean)) return true;
  if (clean === "/api/portfolio/dca/plan") {
    try {
      if (typeof init?.body === "string") {
        const parsed = JSON.parse(init.body) as { save_settings?: boolean };
        return !parsed?.save_settings;
      }
    } catch {
      return false;
    }
  }
  return false;
}

function resolveGetCacheTtl(path: string): number {
  if (
    path.includes("refresh=true") ||
    path.includes("force=true") ||
    path.startsWith("/api/auth/") ||
    path.startsWith("/api/screener/seed/status") ||
    path.startsWith("/api/portfolio/backup")
  ) {
    return 0;
  }
  if (path.startsWith("/api/portfolio/performance")) {
    return 600_000;
  }
  if (
    path.startsWith("/api/portfolio") ||
    path.startsWith("/api/watchlist") ||
    path.startsWith("/api/fx") ||
    path.startsWith("/api/system/status")
  ) {
    return 60_000;
  }
  if (
    path.startsWith("/api/stocks/") ||
    path.startsWith("/api/screener") ||
    path.startsWith("/api/compare")
  ) {
    return 300_000;
  }
  return 0;
}

async function rawExecuteFetch<T>(path: string, init?: RequestInit, allowRetry = true): Promise<T> {
  const url = `${API_BASE}${path}`;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

  let markedSlow = false;
  const slowTimer = setTimeout(() => {
    markedSlow = true;
    slowRequestCount += 1;
    notifyWakeup();
  }, COLD_START_THRESHOLD_MS);

  try {
    const headers = new Headers(init?.headers || {});
    if (!headers.has("Content-Type") && init?.body) {
      headers.set("Content-Type", "application/json");
    }
    const pin = getAppPin();
    if (pin) {
      headers.set("X-App-Pin", pin);
    }

    const res = await fetch(url, {
      ...init,
      headers,
      signal: controller.signal,
      cache: "no-store",
    });

    if ([502, 503, 504].includes(res.status) && allowRetry) {
      await sleep(RETRY_DELAY_MS);
      return rawExecuteFetch<T>(path, init, false);
    }

    if (!res.ok) {
      if (res.status === 401) {
        for (const listener of pinListeners) {
          listener(true);
        }
      }
      let detail = `Erreur serveur (${res.status})`;
      try {
        const errJson = await res.json();
        if (errJson?.detail) detail = String(errJson.detail);
      } catch {
        // ignore JSON parse error
      }
      throw new Error(detail);
    }

    return (await res.json()) as T;
  } catch (err) {
    const isAbort = err instanceof Error && err.name === "AbortError";
    const isNetwork = err instanceof TypeError;
    if ((isNetwork || isAbort) && allowRetry) {
      await sleep(RETRY_DELAY_MS);
      return rawExecuteFetch<T>(path, init, false);
    }
    if (isAbort) {
      throw new Error("Le serveur met trop de temps à répondre (démarrage à froid en cours). Réessayez dans un instant.");
    }
    if (isNetwork) {
      throw new Error("Impossible de joindre l'API backend. Vérifiez que le serveur FastAPI est démarré.");
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
    clearTimeout(slowTimer);
    if (markedSlow) {
      slowRequestCount = Math.max(0, slowRequestCount - 1);
      notifyWakeup();
    }
  }
}

async function executeFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method || "GET").toUpperCase();

  if (method !== "GET") {
    const data = await rawExecuteFetch<T>(path, init);
    if (!isReadOnlyPost(path, init)) {
      clearApiCache();
      if (typeof window !== "undefined") {
        try {
          window.localStorage.removeItem("finscope_portfolio_snapshot_v1");
          window.localStorage.removeItem("finscope_radar_snapshot_v1");
          window.localStorage.removeItem("finscope_screener_snapshot_v1");
        } catch {
          // ignore storage errors
        }
      }
    }
    return data;
  }

  if (path.includes("refresh=true") || path.includes("force=true")) {
    const base = path.split("?")[0];
    clearApiCache(base);
    if (base.startsWith("/api/portfolio")) {
      clearApiCache("/api/portfolio");
    } else if (base.startsWith("/api/stocks/")) {
      const parts = base.split("/");
      if (parts.length >= 4) {
        clearApiCache(`/api/stocks/${parts[3]}`);
      }
      clearApiCache("/api/portfolio");
    }
    const freshData = await rawExecuteFetch<T>(path, init);
    const normalizedPath = path
      .replace(/([?&])force=true\b/g, "$1refresh=false")
      .replace(/([?&])refresh=true\b/g, "$1refresh=false");
    const normTtl = resolveGetCacheTtl(normalizedPath);
    if (normTtl > 0) {
      memoryGetCache.set(normalizedPath, { data: freshData, ts: Date.now() });
      writeSessionCache(normalizedPath, freshData);
    }
    return freshData;
  }

  const ttl = resolveGetCacheTtl(path);
  if (ttl > 0) {
    const cached = memoryGetCache.get(path);
    if (cached && Date.now() - cached.ts < ttl) {
      return cached.data as T;
    }
    const ssHit = readSessionCache<T>(path);
    if (ssHit !== null) {
      memoryGetCache.set(path, { data: ssHit, ts: Date.now() });
      return ssHit;
    }
    const inflight = inFlightGets.get(path);
    if (inflight) {
      return inflight as Promise<T>;
    }

    const reqPromise = rawExecuteFetch<T>(path, init)
      .then((data) => {
        memoryGetCache.set(path, { data, ts: Date.now() });
        writeSessionCache(path, data);
        return data;
      })
      .finally(() => {
        inFlightGets.delete(path);
      });

    inFlightGets.set(path, reqPromise);
    return reqPromise;
  }

  return rawExecuteFetch<T>(path, init);
}

export async function searchAssets(query: string, limit = 12): Promise<SearchResponse> {
  const params = new URLSearchParams({ q: query, limit: String(limit) });
  return executeFetch<SearchResponse>(`/api/search?${params.toString()}`);
}

export async function getFxEurUsd(refresh = false): Promise<FxRateResponse> {
  return executeFetch<FxRateResponse>(`/api/fx/eurusd?${refresh ? "force=true" : "refresh=false"}`);
}

export async function getFxRate(
  fromCurrency: string,
  toCurrency = "EUR",
  refresh = false
): Promise<FxRateResponse> {
  const params = new URLSearchParams({
    from: fromCurrency,
    to: toCurrency,
  });
  params.set(refresh ? "force" : "refresh", String(refresh));
  return executeFetch<FxRateResponse>(`/api/fx/rate?${params.toString()}`);
}

export async function getStockOverview(ticker: string, refresh = false): Promise<StockOverviewResponse> {
  return executeFetch<StockOverviewResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/overview?refresh=${refresh}`
  );
}

export async function getStockPrices(
  ticker: string,
  period = "MAX",
  currency?: string,
  refresh = false
): Promise<PriceHistoryResponse> {
  const params = new URLSearchParams({ period, refresh: String(refresh) });
  if (currency) params.set("currency", currency);
  return executeFetch<PriceHistoryResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/prices?${params.toString()}`
  );
}

export async function getStockFundamentals(
  ticker: string,
  frequency: "annual" | "quarterly" = "annual",
  perShare = false,
  refresh = false
): Promise<FundamentalsResponse> {
  const params = new URLSearchParams({
    frequency,
    per_share: String(perShare),
    refresh: String(refresh),
  });
  return executeFetch<FundamentalsResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/fundamentals?${params.toString()}`
  );
}

export async function getStockSurprises(ticker: string, refresh = false): Promise<SurprisesResponse> {
  return executeFetch<SurprisesResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/surprises?refresh=${refresh}`
  );
}

export async function getStockSegments(ticker: string, refresh = false): Promise<SegmentsResponse> {
  return executeFetch<SegmentsResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/segments?refresh=${refresh}`
  );
}

export async function getStockNews(
  ticker: string,
  limit = 5,
  refresh = false
): Promise<StockNewsResponse> {
  return executeFetch<StockNewsResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/news?limit=${limit}&refresh=${refresh}`
  );
}

export async function getStockScoreHistory(
  ticker: string,
  refresh = false
): Promise<ScoreHistoryResponse> {
  return executeFetch<ScoreHistoryResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/score-history?refresh=${refresh}`
  );
}

export async function getStockPeers(
  ticker: string,
  options?: { extra?: string[]; exclude?: string[]; refresh?: boolean }
): Promise<PeersComparisonResponse> {
  const params = new URLSearchParams();
  if (options?.extra?.length) params.set("extra", options.extra.join(","));
  if (options?.exclude?.length) params.set("exclude", options.exclude.join(","));
  if (options?.refresh) params.set("refresh", "true");
  const qs = params.toString();
  return executeFetch<PeersComparisonResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/peers${qs ? `?${qs}` : ""}`
  );
}

export async function updatePeerOverride(
  ticker: string,
  peerTicker: string | null,
  action: "ADD" | "EXCLUDE" | "REMOVE" | "RESET"
): Promise<PeerOverridesResponse> {
  return executeFetch<PeerOverridesResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/peers/overrides`,
    {
      method: "PUT",
      body: JSON.stringify({ peer_ticker: peerTicker, action }),
    }
  );
}

export async function postFairValue(
  ticker: string,
  body: {
    expected_growth_pct: number;
    exit_multiple: number;
    required_return_pct: number;
    horizon_years?: number;
    metric_used?: "FCF" | "EPS";
  }
): Promise<FairValueResponse> {
  return executeFetch<FairValueResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/fair-value`,
    {
      method: "POST",
      body: JSON.stringify(body),
    }
  );
}

export async function getPortfolio(refresh = false): Promise<PortfolioDashboardResponse> {
  return executeFetch<PortfolioDashboardResponse>(`/api/portfolio?${refresh ? "force=true" : "refresh=false"}`);
}

export async function getTickerPortfolioActivity(
  ticker: string
): Promise<TickerPortfolioActivityResponse> {
  return executeFetch<TickerPortfolioActivityResponse>(
    `/api/portfolio/ticker/${encodeURIComponent(ticker)}/activity`
  );
}

export async function savePortfolioCash(cash_eur: number): Promise<{ cash_eur: number }> {
  return executeFetch<{ cash_eur: number }>("/api/portfolio/cash", {
    method: "PUT",
    body: JSON.stringify({ cash_eur }),
  });
}

export async function getPortfolioPerformance(
  period = "1Y",
  benchmark = "^SP500TR",
  currency = "EUR",
  mode: "real" | "backtest" = "real",
  refresh = false
): Promise<PortfolioPerformanceResponse> {
  const params = new URLSearchParams({
    period,
    benchmark,
    currency,
    mode,
  });
  params.set(refresh ? "force" : "refresh", String(refresh));
  return executeFetch<PortfolioPerformanceResponse>(`/api/portfolio/performance?${params.toString()}`);
}

export async function createPortfolioPosition(body: {
  ticker: string;
  asset_type?: "EQUITY" | "ETF";
  envelope: "PEA" | "CTO";
  quantity?: number;
  pru?: number;
  invested_amount?: number;
  currency?: string;
  purchase_date?: string;
  fees_eur?: number;
  notes?: string;
}): Promise<PortfolioPositionItem> {
  return executeFetch<PortfolioPositionItem>("/api/portfolio/positions", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function updatePortfolioPosition(
  positionId: number,
  body: {
    asset_type?: "EQUITY" | "ETF";
    envelope?: "PEA" | "CTO";
    quantity?: number;
    pru?: number;
    invested_amount?: number;
    clear_quantity_pru?: boolean;
    currency?: string;
    purchase_date?: string;
    fees_eur?: number;
    notes?: string;
  }
): Promise<PortfolioPositionItem> {
  return executeFetch<PortfolioPositionItem>(`/api/portfolio/positions/${positionId}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export async function reinforcePortfolioPosition(
  positionId: number,
  body: {
    amount?: number;
    quantity?: number;
    price: number;
    currency: "EUR" | "USD";
    purchase_date?: string;
    fees_eur?: number;
    notes?: string;
  }
): Promise<PortfolioPositionItem> {
  return executeFetch<PortfolioPositionItem>(`/api/portfolio/positions/${positionId}/reinforce`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function sellPortfolioPosition(
  positionId: number,
  body: {
    mode: "full" | "partial";
    sell_percent?: number;
    sell_quantity?: number;
    sell_amount?: number;
    sell_price: number;
    sell_currency: "EUR" | "USD";
    sale_date?: string;
    notes?: string;
  }
): Promise<PortfolioSellResponse> {
  return executeFetch<PortfolioSellResponse>(`/api/portfolio/positions/${positionId}/sell`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function deletePortfolioPosition(positionId: number): Promise<{ deleted: boolean; id: number }> {
  return executeFetch<{ deleted: boolean; id: number }>(`/api/portfolio/positions/${positionId}`, {
    method: "DELETE",
  });
}

export async function deletePortfolioSale(saleId: number): Promise<{ deleted: boolean; id: number }> {
  return executeFetch<{ deleted: boolean; id: number }>(`/api/portfolio/sales/${saleId}`, {
    method: "DELETE",
  });
}

export async function getWatchlist(refresh = false): Promise<WatchlistResponse> {
  return executeFetch<WatchlistResponse>(`/api/watchlist?${refresh ? "force=true" : "refresh=false"}`);
}

export async function upsertWatchlistItem(body: {
  ticker: string;
  target_price?: number;
  target_currency?: string;
  notes?: string;
}): Promise<WatchlistItemEnriched> {
  return executeFetch<WatchlistItemEnriched>("/api/watchlist", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function updateWatchlistItem(
  itemId: number,
  body: {
    target_price?: number;
    clear_target?: boolean;
    target_currency?: string;
    notes?: string;
  }
): Promise<WatchlistItemEnriched> {
  return executeFetch<WatchlistItemEnriched>(`/api/watchlist/${itemId}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export async function deleteWatchlistItem(itemId: number): Promise<{ deleted: boolean; id: number }> {
  return executeFetch<{ deleted: boolean; id: number }>(`/api/watchlist/${itemId}`, {
    method: "DELETE",
  });
}

export async function deleteWatchlistByTicker(ticker: string): Promise<{ deleted: boolean; ticker: string }> {
  return executeFetch<{ deleted: boolean; ticker: string }>(
    `/api/watchlist/by-ticker/${encodeURIComponent(ticker)}`,
    { method: "DELETE" }
  );
}

export async function getScreener(params: ScreenerQueryParams = {}): Promise<ScreenerResponse> {
  const qs = new URLSearchParams();
  for (const [key, val] of Object.entries(params)) {
    if (val === undefined || val === null || val === "") continue;
    qs.set(key, String(val));
  }
  const query = qs.toString();
  return executeFetch<ScreenerResponse>(`/api/screener${query ? `?${query}` : ""}`);
}

export async function startScreenerSeed(body?: {
  only_missing?: boolean;
  batch_size?: number;
  delay_seconds?: number;
  limit?: number;
}): Promise<SeedStatusResponse> {
  return executeFetch<SeedStatusResponse>("/api/screener/seed", {
    method: "POST",
    body: JSON.stringify(body || { only_missing: true }),
  });
}

export async function getScreenerSeedStatus(): Promise<SeedStatusResponse> {
  return executeFetch<SeedStatusResponse>("/api/screener/seed/status");
}

export async function getStockAnalysts(ticker: string, refresh = false): Promise<AnalystsResponse> {
  return executeFetch<AnalystsResponse>(
    `/api/stocks/${encodeURIComponent(ticker)}/analysts?refresh=${refresh}`
  );
}

export async function getSystemStatus(refresh = false): Promise<SystemStatusResponse> {
  return executeFetch<SystemStatusResponse>(`/api/system/status?refresh=${refresh}`);
}

export async function clearBackendCache(prefix?: string): Promise<{ cleared: number }> {
  const qs = prefix ? `?prefix=${encodeURIComponent(prefix)}` : "";
  return executeFetch<{ cleared: number }>(`/api/system/cache/clear${qs}`, {
    method: "POST",
  });
}

export async function getOpportunityRadar(refresh = false): Promise<OpportunityRadarResponse> {
  return executeFetch<OpportunityRadarResponse>(`/api/portfolio/radar?refresh=${refresh}`);
}

export async function getDcaSettings(): Promise<DcaSettings> {
  return executeFetch<DcaSettings>("/api/portfolio/dca/settings");
}

export async function saveDcaSettings(body: DcaSettings): Promise<DcaSettings> {
  return executeFetch<DcaSettings>("/api/portfolio/dca/settings", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export async function postDcaPlan(body: {
  amount_eur: number;
  etf_target_pct: number;
  mode: "standard" | "opportunistic";
  save_settings?: boolean;
}): Promise<DcaPlanResponse> {
  return executeFetch<DcaPlanResponse>("/api/portfolio/dca/plan", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function getProjectionDefaults(refresh = false): Promise<ProjectionDefaultsResponse> {
  return executeFetch<ProjectionDefaultsResponse>(
    `/api/portfolio/projections/defaults?refresh=${refresh}`
  );
}

export async function postProjections(body: ProjectionRequest): Promise<ProjectionResponse> {
  return executeFetch<ProjectionResponse>("/api/portfolio/projections", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

function triggerBrowserDownload(blob: Blob, filename: string) {
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

export async function downloadPortfolioCsv(kind: "positions" | "sales"): Promise<void> {
  const pin = getAppPin();
  const headers: Record<string, string> = {};
  if (pin) headers["X-App-Pin"] = pin;

  const res = await fetch(`${API_BASE}/api/portfolio/export/csv?kind=${kind}`, {
    headers,
  });
  if (res.status === 401) {
    for (const listener of pinListeners) {
      listener(true);
    }
  }
  if (!res.ok) {
    throw new Error(`Export CSV impossible (${res.status}).`);
  }
  const blob = await res.blob();
  const today = new Date().toISOString().slice(0, 10);
  triggerBrowserDownload(blob, `finscope-${kind}-${today}.csv`);
}

export async function downloadPortfolioBackup(): Promise<void> {
  const backup = await executeFetch<PortfolioBackupPayload>("/api/portfolio/backup");
  const blob = new Blob([JSON.stringify(backup, null, 2)], { type: "application/json" });
  const today = new Date().toISOString().slice(0, 10);
  triggerBrowserDownload(blob, `finscope-backup-${today}.json`);
}

export async function restorePortfolioBackup(
  payload: PortfolioBackupPayload
): Promise<PortfolioRestoreResponse> {
  return executeFetch<PortfolioRestoreResponse>("/api/portfolio/restore", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function peekPortfolioPerformanceCache(
  period = "1Y",
  benchmark = "^SP500TR",
  currency = "EUR",
  mode: "real" | "backtest" = "real"
): PortfolioPerformanceResponse | null {
  const qs = new URLSearchParams();
  qs.set("period", period);
  qs.set("benchmark", benchmark);
  qs.set("currency", currency);
  qs.set("mode", mode);
  qs.set("force", "false");
  const path = `/api/portfolio/performance?${qs.toString()}`;
  const mem = memoryGetCache.get(path);
  if (mem && Date.now() - mem.ts < 600_000) {
    return mem.data as PortfolioPerformanceResponse;
  }
  const ss = readSessionCache<PortfolioPerformanceResponse>(path);
  if (ss) {
    memoryGetCache.set(path, { data: ss, ts: Date.now() });
    return ss;
  }
  return null;
}

const prefetchedTickers = new Set<string>();

export async function prefetchStockOverview(ticker: string): Promise<void> {
  const sym = ticker.trim().toUpperCase();
  if (!sym) return;
  const path = `/api/stocks/${encodeURIComponent(sym)}/overview?refresh=false`;
  const cached = memoryGetCache.get(path);
  if (cached && Date.now() - cached.ts < 300_000) return;
  if (inFlightGets.has(path) || prefetchedTickers.has(sym)) return;
  prefetchedTickers.add(sym);
  try {
    await getStockOverview(sym, false);
  } catch {
    prefetchedTickers.delete(sym);
  }
}
