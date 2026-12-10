// Types and calls for the cover API (apps/api/coverapi/main.py).

export type Step =
  | "import"
  | "hull"
  | "cut"
  | "flatten"
  | "export"
  | "improve"
  | "ai"
  | "rain"
  | "drape"
  | "drawing-build";
export const STEPS: Step[] = ["import", "hull", "cut", "flatten", "export"];
export const STEP_LABEL: Record<Step, string> = {
  import: "Import",
  hull: "Cover surface",
  cut: "Seams and panels",
  flatten: "Flat patterns",
  export: "Cut pieces",
  improve: "Seams added by the program",
  ai: "AI advice",
  rain: "Rain simulation",
  drape: "Drape simulation",
  "drawing-build": "Cover from the drawing",
};

/** The drape simulation (drape.json, ADR-056): the sewn cover falling over the furniture. */
export interface Drape {
  engine?: string;
  fold_area_m2: number;
  fold_share_pct: number;
  max_fold_deg: number;
  max_stretch_pct: number;
  tight_share_pct: number;
  max_sag_mm: number;
  touching_share_pct: number;
  seconds_simulated: number;
  run_s: number;
  points: number;
  frames: number;
  faces: number[][];
  frame_box_mm: [number[], number[]];
  points_per_frame: number;
  ai?: {
    verdict?: string;
    summary?: string;
    problems?: string[];
    advice?: string[];
    error?: string;
  };
  wet?: {
    ponds: number;
    pond_volume_l: number;
    pond_area_m2: number;
    deepest_mm: number;
    flat_area_m2: number;
    growing_ponds: number;
    dry: boolean;
    pond_points_pct?: number;
    flat_points_pct?: number;
    stream_points_pct?: number;
    ai?: string | null;
  };
}

/** The rain simulation (rain.json, ADR-049). */
export interface Rain {
  cover_area_m2: number;
  ponds: {
    area_m2: number;
    volume_l: number;
    max_depth_mm: number;
    span_mm: number;
    volume_with_sag_l: number;
    keeps_growing: boolean;
    centre_mm: number[];
  }[];
  pond_area_m2: number;
  pond_volume_l: number;
  flat_area_m2: number;
  growing_ponds: number;
  exits: Record<string, number>;
  seams_along: { seam: string; run_mm: number }[];
  dry: boolean;
  drops: { path: number[][]; ends: string }[];
  ai?: {
    verdict?: string;
    summary?: string;
    risks?: string[];
    suggestions?: string[];
    error?: string;
  };
}

export type Status = "draft" | "checked" | "production";

export interface Revision {
  number: number;
  time: number;
  parameter_hash: string;
  trial: string[];
  status: Status;
  panels: number;
  max_stretch_pct: number;
  roll_length_mm: number | null;
  warnings: number;
}

export interface ModelBrief {
  id: string;
  family: string | null;
  category?: string | null;
  status: Status;
  tags: string[];
  notes: string;
  /** kept, but needs no cover: not in the shop, not on the Desk (Rens, 9 Oct 2026) */
  no_cover?: boolean;
  no_cover_reason?: string;
  steps_done: Step[];
  files: string[];
  size_mm?: number[];
  source?: string;
  panels?: number;
  max_stretch_pct?: number;
  warnings: string[];
  grade: "ready" | "check" | "failed";
  reasons: string[];
  roll_length_mm?: number | null;
  kind?: Kind | null;
  /** the retired definitive approval (ADR-047), history only since ADR-128 */
  approval?: Approval | null;
  dxf_ok?: boolean; // the cutting table's DXF: only for an approved cover (ADR-079, 128)
  desk_status?: string;
  /** the Desk's approval, the only one (ADR-128) */
  desk_approved?: { by: string; time: number; revision: number | null } | null;
  /** the PDFs stamped by that approval, while it holds (approved/<name>) */
  stamped?: string[];
}

/** What an uploaded file is: the furniture, or only the cover surface (kind.json). */
export interface Kind {
  guess: "product" | "cover" | null;
  sure: boolean;
  measures?: { sides_closed: number; floor_share: number; skin_ratio: number };
  reasons?: string[];
  confirmed: boolean;
  kind: "product" | "cover" | null;
}

export interface JobStep {
  name: Step;
  status: "waiting" | "running" | "done" | "failed" | "interrupted";
  log: string;
  started?: number;
  finished?: number;
}

export interface Job {
  id: string;
  model_id: string;
  status: "queued" | "running" | "done" | "failed" | "interrupted";
  steps: JobStep[];
  error?: string;
  trial: Record<string, unknown>;
  created: number;
  /** limits.job_timeout_s: a step that runs longer is stopped (ADR-123, ADR-129) */
  timeout_s?: number;
  rerun_of?: string;
}

/** The mail outbox (ADR-129): waiting and failed mails, and the send attempts (no texts). */
export interface MailOutbox {
  configured: boolean;
  pending: number;
  failed: number;
  outbox: {
    id: number;
    created: number;
    kind: string;
    recipient: string;
    subject: string;
    status: "pending" | "failed";
    attempts: number;
    next_try: number;
    last_error: string | null;
    can_retry: number;
  }[];
  log: {
    time: number;
    kind: string;
    recipient: string;
    subject: string;
    result: string;
    error: string | null;
  }[];
}

/** A job that will not change any more (done, failed, or interrupted by a restart). */
export const jobFinished = (j: Pick<Job, "status">) =>
  j.status === "done" || j.status === "failed" || j.status === "interrupted";

/** What the program read from a drawing (drawing_read.json, ADR-081). */
export interface DrawingRead {
  code: string;
  status: "built" | "needs a person";
  reader: "outline" | "views" | "plan-profile" | "ai" | null;
  reasons: string[];
  pieces?: number;
  vents?: number;
  features?: { vents_total?: number | null; vents_from?: string | null };
  views?: { scale_from: string; views: { kind: string; size_cm: number[] }[] };
  solid?: { how: string[]; fits_3d_view: number };
  outline?: {
    fits_3d_view: number | null;
    conflicts: { size: string; written_cm: number; outline_gives_cm: number }[];
  };
  job?: { id: string; status: string; error?: string } | null;
}

export interface PatternPanel {
  id: string;
  name: string;
  flat_width_mm: number;
  flat_length_mm: number;
  stretch: { quantile_pct: number; max_pct: number };
  fits_roll: boolean;
}

export interface Piece {
  id: string;
  name: string;
  quantity: number;
  size_mm: number[];
  area_m2: number;
  note: string;
}

export interface Diff {
  panels: {
    name: string;
    change: string;
    before_mm?: number[];
    after_mm?: number[];
  }[];
  settings: { key: string; before: unknown; after: unknown }[];
}

export interface ModelDetail extends ModelBrief {
  hull?: {
    area_m2: number;
    hem: { length_mm: number; height_mm: number };
  } | null;
  cut?: {
    panels: { name: string; region: string; area_m2: number }[];
    seams: { id: string; kind: string; length_mm: number }[];
    hem_length_mm: number;
    skirt_height_mm?: number[];
  };
  pattern?: {
    summary: {
      panels: number;
      max_stretch_pct: number;
      fabric_area_m2: number;
    };
    panels: PatternPanel[];
    parameter_hash: string;
  };
  finished?: { pieces: Piece[]; sheet?: { roll_length_mm: number } };
  diff?: Diff | null;
  job?: Job | null;
  revisions?: Revision[];
  /** its Workshop line (approved or produced: fit, revision to cut), ADR-126 */
  workshop?: WorkshopItem | null;
}

export type Scalar = string | number | boolean;

export interface ParamSpec {
  key: string;
  group: string;
  default: Scalar;
  kind: "bool" | "int" | "number" | "choice" | "str";
  choices: string[] | null;
  comment: string;
  to_confirm: boolean;
  server_only?: boolean; // set on the server only, never per cover (ADR-123)
}

export interface ModelParams {
  values: Record<string, Scalar>;
  sources: Record<string, string>;
}

async function json<T>(r: Response): Promise<T> {
  if (r.status === 401 && !r.url.includes("/api/auth/")) {
    window.dispatchEvent(new Event("login-needed")); // the session ended: show the login
  }
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const body = await r.json();
      if (body.detail)
        msg =
          typeof body.detail === "string"
            ? body.detail
            : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return (await r.json()) as T;
}

export const api = {
  models: () => fetch("/api/models").then((r) => json<ModelBrief[]>(r)),
  model: (id: string) =>
    fetch(`/api/models/${id}`).then((r) => json<ModelDetail>(r)),
  job: (id: string) => fetch(`/api/jobs/${id}`).then((r) => json<Job>(r)),
  /** Run again: an interrupted or failed job, the same steps (ADR-129). */
  rerunJob: (id: string) =>
    fetch(`/api/jobs/${id}/rerun`, { method: "POST" }).then((r) =>
      json<Job>(r),
    ),
  specs: () => fetch("/api/parameters").then((r) => json<ParamSpec[]>(r)),
  params: (id: string) =>
    fetch(`/api/models/${id}/parameters`).then((r) => json<ModelParams>(r)),
  saveParams: (id: string, values: Record<string, Scalar>) =>
    fetch(`/api/models/${id}/parameters`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values }),
    }).then((r) => json<ModelParams>(r)),
  run: (id: string, steps: Step[] | null, trial: Record<string, Scalar>) =>
    fetch(`/api/models/${id}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ steps, trial }),
    }).then((r) => json<Job>(r)),
  families: () => fetch("/api/families").then((r) => json<string[]>(r)),
  categories: () =>
    fetch("/api/categories").then((r) =>
      json<
        {
          group: string;
          category: string;
          name: string;
          on_suns_site: boolean;
        }[]
      >(r),
    ),
  setInfo: (
    id: string,
    info: Partial<
      Pick<
        ModelBrief,
        | "family"
        | "category"
        | "status"
        | "tags"
        | "notes"
        | "no_cover"
        | "no_cover_reason"
      >
    >,
  ) =>
    fetch(`/api/models/${id}/info`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(info),
    }).then((r) =>
      json<Pick<ModelBrief, "family" | "status" | "tags" | "notes">>(r),
    ),
  compare: (id: string, a: number, b: number) =>
    fetch(`/api/models/${id}/compare?a=${a}&b=${b}`).then((r) => json<Diff>(r)),
  batch: (model_ids: string[], steps: Step[] | null) =>
    fetch("/api/batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_ids, steps }),
    }).then((r) => json<{ jobs: Job[] }>(r)),
  setKind: (id: string, kind: "product" | "cover") =>
    fetch(`/api/models/${id}/kind`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind }),
    }).then((r) => json<{ kind: Kind; job: Job | null }>(r)),
  /** Route A: a drawing (PDF) read by the program and built as a cover (ADR-081). */
  uploadDrawing: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return fetch("/api/models/drawing", { method: "POST", body: form }).then(
      (r) => json<{ model_id: string; code: string; job: Job }>(r),
    );
  },
  rebuildDrawing: (id: string) =>
    fetch(`/api/models/${id}/drawing`, { method: "POST" }).then((r) =>
      json<{ model_id: string; job: Job }>(r),
    ),
  aiReadDrawing: (id: string) =>
    fetch(`/api/models/${id}/drawing/ai`, { method: "POST" }).then((r) =>
      json<{ model_id: string; job: Job }>(r),
    ),
  drawingRead: (id: string) =>
    fetch(`/api/models/${id}/drawing`).then((r) => json<DrawingRead>(r)),
  upload: (file: File, units: string, up: string) => {
    const form = new FormData();
    form.append("file", file);
    if (units) form.append("units", units);
    if (up) form.append("up", up);
    return fetch("/api/models", { method: "POST", body: form }).then((r) =>
      json<{ model_id: string; job: Job }>(r),
    );
  },
};

export const fileUrl = (id: string, name: string) =>
  `/api/models/${id}/files/${name}`;

export const cm = (mm: number) => `${(mm / 10).toFixed(1)} cm`;

export const revisionUrl = (id: string, n: number, name: string) =>
  `/api/models/${id}/revisions/${n}/${name}`;

export interface AiReview {
  time: number;
  model: string;
  summary: string;
  target_pieces: number | null;
  pieces_now: number;
  problems: string[];
  suggestions: { action: string; value: number | null; reason: string }[];
  applied: { action: string; value: number | null }[];
}

export const ACTION_LABEL: Record<string, string> = {
  drop_program_seams: "Remove the seams the program added",
  skirt_one_piece: "Skirt in one piece",
  no_walls: "No separate wall pieces",
  smoother_surface: "Calmer cover surface (15 mm, bridge 15 cm, smooth)",
  set_skirt_height: "Skirt at this height",
};

// ---- logins, the admin page and approvals (ADR-047)

export interface User {
  id: number;
  username: string;
  name: string;
  email: string | null;
  /** workshop: Work → Workshop, the Desk read-only, fits and notes (ADR-128) */
  role: "admin" | "editor" | "viewer" | "workshop";
  can_approve: boolean;
  active: boolean;
  last_login: number | null;
  has_password: boolean;
  invited_until?: number | null;
  desk_approver?: boolean; // approves at the Desk (admin or desk.approvers): starts on Work → Desk
}

/** The retired definitive approval (approval.json, ADR-047): history since ADR-128. */
export interface Approval {
  approved_by: string;
  name: string;
  time: number;
  revision: number | null;
  note: string;
  valid: boolean;
  legacy?: boolean;
}

export interface MailSettings {
  host?: string;
  port?: number;
  security?: string;
  username?: string;
  sender?: string;
  password_set?: boolean;
}

const send = (method: string, url: string, body?: unknown) =>
  fetch(url, {
    method,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const auth = {
  me: () =>
    fetch("/api/auth/me").then((r) => json<{ user: User; auth: boolean }>(r)),
  login: (username: string, password: string) =>
    send("POST", "/api/auth/login", { username, password }).then((r) =>
      json<{
        user?: User;
        two_factor?: boolean;
        challenge?: string;
        sent_to?: string;
      }>(r),
    ),
  verify: (challenge: string, code: string, remember: boolean) =>
    send("POST", "/api/auth/verify", { challenge, code, remember }).then((r) =>
      json<{ user: User }>(r),
    ),
  logout: () =>
    send("POST", "/api/auth/logout").then((r) => json<{ ok: boolean }>(r)),
  invite: (token: string) =>
    fetch(`/api/auth/invite/${token}`).then((r) =>
      json<{ username: string; name: string }>(r),
    ),
  changePassword: (old: string, nw: string) =>
    send("POST", "/api/auth/password", { old, new: nw }).then((r) =>
      json<{ ok: boolean }>(r),
    ),
  setPassword: (token: string, password: string) =>
    send("POST", `/api/auth/invite/${token}`, { password }).then((r) =>
      json<{ user: User }>(r),
    ),
};

export interface Invite {
  link: string | null;
  mailed: boolean;
  mail_problem: string | null;
  days?: number;
}

export interface CustomerRequest {
  id: number;
  created: number;
  name: string;
  email: string;
  phone: string | null;
  note: string | null;
  source: string;
  status: string;
  quote: {
    product: string;
    shape: string;
    sizes_cm: Record<string, number>;
    colour: string;
    pieces: unknown[];
    fabric_m2: number;
    roll_m: number;
    price: {
      cost_eur: number;
      sale_eur: number;
      labour_minutes: number;
      placeholder_prices: boolean;
    };
  } | null;
}
/** The API for AI agents (ADR-139): partner keys and the daily counts. */
export interface AgentApiState {
  enabled_on_live: boolean;
  limits: Record<string, number>;
  keys: {
    id: number;
    name: string;
    shown: string;
    created: number;
    created_by: string | null;
    company_id: number | null;
    company: string | null;
    revoked: number | null;
  }[];
  usage: { day: string; who: string; endpoint: string; count: number }[];
  companies: { id: number; name: string; status: string }[];
}

export interface WebshopSettings {
  keys: { name: string; created: number }[];
  embed_origins: string[];
  request_email: string;
}

/** One web picture the photo test held against the photo (ADR-112). */
export interface PhotoTestCandidate {
  url: string;
  title: string;
  from: string;
  match: string;
  picture: string;
  thumb: string;
  similarity: number | null;
  same: boolean | null;
  why: string;
  sizes: Record<string, string>;
  sizes_text: string[];
}

/** The admin's photo test (ADR-112): each step of a suggestion, nothing kept. */
export interface PhotoTest {
  proposal: {
    product: string;
    label: string;
    sizes: Record<string, number | boolean>;
    check: string[];
    summary: string;
    recognised?: { url: string; name: string } | null;
    comparable?: { url: string; title: string } | null;
  } | null;
  error: string | null;
  seconds: number;
  cost_eur: number;
  settings: Record<string, unknown>;
  trace: {
    image_search?: {
      off?: boolean;
      error?: string;
      labels: string[];
      names: string[];
      entities: { name: string; score: number }[];
      pages: {
        url: string;
        title: string;
        image: string;
        match: string;
      }[];
      images: { full: string[]; partial: string[] };
      similar: string[];
      other_pages: number;
    };
    identify?: Record<string, unknown>;
    identify_error?: string;
    searches?: Record<string, { url: string; title: string; same?: boolean }[]>;
    candidates?: PhotoTestCandidate[];
    page?: Record<string, unknown>;
    answer?: Record<string, unknown>;
    basis?: Record<string, unknown>;
    search_error?: string;
  };
}

export const shopAdmin = {
  photoTest: (photos: File[], url: string, lang: string) => {
    const form = new FormData();
    for (const p of photos) form.append("photos", p);
    form.append("url", url);
    form.append("lang", lang);
    return fetch("/api/admin/shop/photo-test", {
      method: "POST",
      body: form,
    }).then((r) => json<PhotoTest>(r));
  },
  settings: () =>
    fetch("/api/admin/shop/settings").then((r) =>
      json<{ settings: Record<string, unknown>; missing: string[] }>(r),
    ),
  saveSettings: (body: Record<string, unknown>) =>
    send("PUT", "/api/admin/shop/settings", body).then((r) =>
      json<{ settings: Record<string, unknown>; missing: string[] }>(r),
    ),
  cms: () =>
    fetch("/api/admin/cms").then((r) =>
      json<{
        draft: Record<string, unknown>;
        live: Record<string, unknown>;
        history: string[];
        preview: string;
        revision: string;
      }>(r),
    ),
  command: (text: string) =>
    send("POST", "/api/admin/cms/command", { text }).then((r) =>
      json<{ summary: string; changes: { path: string; value: unknown }[] }>(r),
    ),
  // the draft revision the admin checked: a draft changed since is refused (security audit)
  publish: (revision: string) =>
    send("POST", "/api/admin/cms/publish", { revision }).then((r) =>
      json<{ previous_version: string }>(r),
    ),
  discard: () =>
    send("POST", "/api/admin/cms/discard").then((r) => json<unknown>(r)),
  restore: (v: string) =>
    send("POST", `/api/admin/cms/restore/${v}`).then((r) => json<unknown>(r)),
  orders: () =>
    fetch("/api/admin/orders").then((r) =>
      json<{ orders: ShopOrder[]; statuses: string[] }>(r),
    ),
  setStatus: (id: number, status: string) =>
    send("PUT", `/api/admin/orders/${id}`, { status }).then((r) =>
      json<unknown>(r),
    ),
  /** testPayment: an admin sends an order paid with a Mollie test payment anyway (ADR-172) */
  produce: (id: number, testPayment = false) =>
    send(
      "POST",
      `/api/admin/orders/${id}/produce${testPayment ? "?test_payment=true" : ""}`,
    ).then((r) => json<{ model_id: string }>(r)),
  linkKey: () =>
    send("POST", "/api/admin/shop/link-key").then((r) =>
      json<{ key: string; note: string }>(r),
    ),
  translate: () =>
    send("POST", "/api/admin/cms/translate").then((r) =>
      json<{ translated: number; texts: number; languages: string[] }>(r),
    ),
  matches: () =>
    fetch("/api/admin/matches").then((r) =>
      json<{ requests: MatchRequest[]; mode: string }>(r),
    ),
  answerMatch: (id: number, chosen: string, note: string) =>
    send("PUT", `/api/admin/matches/${id}`, { chosen, note }).then((r) =>
      json<{ changed: boolean }>(r),
    ),
  learning: () =>
    fetch("/api/admin/learning").then((r) =>
      json<{
        bands: LearningBand[];
        threshold_pct: number;
        choice_pct: number;
        mode: string;
      }>(r),
    ),
  feedback: () =>
    fetch("/api/admin/feedback").then((r) =>
      json<{ feedback: FitFeedback[] }>(r),
    ),
};

// ADR-064: a customer's sizes against our range, a colleague's answer, and what we learn.
export interface MatchCandidate {
  model_id: string;
  name: string;
  size_cm: number[];
  score_pct: number;
  sizes: { size: string; difference_cm: number; verdict: string }[];
}
export interface MatchRequest {
  id: number;
  created: number;
  email: string | null;
  name: string | null;
  lang: string | null;
  product: string;
  given: Record<string, number | boolean>;
  result: {
    customer_cm: number[];
    matches: MatchCandidate[];
    decision: string;
    chosen_entry?: MatchCandidate;
  };
  best_model: string | null;
  best_pct: number | null;
  decision: string;
  mode: string;
  status: string;
  chosen: string | null;
  chosen_by: string | null;
  changed: number | null;
  note: string | null;
}
export interface LearningBand {
  band: string;
  requests: number;
  answered_by_staff: number;
  changed: number;
  custom_chosen: number;
  orders: number;
  fit_answers: number;
  fit_avg: number | null;
  returns: number;
}
/** Work → Workshop (ADR-124): an approved or produced cover, read-only. */
export interface WorkshopItem {
  id: string;
  code: string;
  drawing: boolean;
  arrangement: boolean;
  status: "approved" | "produced";
  approved: { by: string; time: number } | null;
  produced: { by: string; time: number } | null;
  since: number | null;
  /** cutting-list.pdf, sizes.pdf, checklist.pdf, cut.svg, cut.dxf: what exists */
  files: string[];
  /** the approval gate lets the cutting table's DXF through (ADR-079/115/120) */
  dxf_ok: boolean;
  /** the PDFs stamped by the Desk's approval, while it holds (ADR-128) */
  stamped?: string[];
  /** the revision the Desk marked to cut */
  revision: { n: number; dxf: boolean; dxf_ok: boolean } | null;
  fit: {
    fits: boolean;
    note: string;
    by: string;
    time: number;
    measured: number;
    worst: { label: string; diff_mm: number } | null;
  } | null;
  pieces: number;
  vents: number;
  products: string[];
  has_picture: boolean;
}
/** A shop order waiting for production or in it, as Work → Workshop shows it: no price, no
 * e-mail address (the workshop login sees it; ADR-128). */
export interface WorkshopOrder {
  id: number;
  created: number;
  status: string;
  model_id: string | null;
  released: number | null;
  released_by: string | null;
  product: string | null;
  colour: string | null;
  sizes_cm: Record<string, number | boolean | string> | null;
  stock: string | null;
  qty: number;
  company: string | null;
  customer: string | null;
  city: string | null;
  desk_status?: string;
  dxf_ok?: boolean;
}
export const workshop = {
  list: () =>
    fetch("/api/workshop").then((r) =>
      json<{
        items: WorkshopItem[];
        gate: boolean;
        orders?: WorkshopOrder[];
        can_produce?: boolean;
      }>(r),
    ),
};

export interface FitFeedback {
  id: number;
  created: number;
  order_id: number;
  /** the cover the order was cut from (once produced) */
  model_id?: string | null;
  score: number;
  comment: string | null;
  photo: string | null;
}

export interface ShopOrder {
  id: number;
  created: number;
  status: string;
  email: string;
  total_eur: number;
  model_id: string | null;
  token: string;
  /** when and by whom it was sent to production (ADR-128) */
  released?: number | null;
  released_by?: string | null;
  data: {
    customer: Record<string, string | boolean>;
    shipping_eur: number;
    /** a line of a B2B order on account (ADR-104) */
    b2b?: { order: number; po: string; qty: number; company: string };
    /** Mollie's mode of the payment that paid it: "test" moved no money (ADR-172) */
    payment_mode?: string;
    quote: {
      input: { support: string };
      quote: {
        product: string;
        colour: string;
        sizes_cm: Record<string, number>;
      };
    };
  };
}

export const admin = {
  requests: () =>
    fetch("/api/admin/requests").then((r) =>
      json<{ requests: CustomerRequest[] }>(r),
    ),
  webshop: () =>
    fetch("/api/admin/webshop").then((r) => json<WebshopSettings>(r)),
  setWebshop: (body: Partial<WebshopSettings> & { revoke?: string }) =>
    send("PUT", "/api/admin/webshop", body).then((r) =>
      json<WebshopSettings>(r),
    ),
  newKey: (name: string) =>
    send("POST", "/api/admin/webshop/keys", { name }).then((r) =>
      json<{ name: string; key: string; note: string }>(r),
    ),
  agentApi: () =>
    fetch("/api/admin/agent-api").then((r) => json<AgentApiState>(r)),
  newAgentKey: (name: string, company_id: number | null) =>
    send("POST", "/api/admin/agent-api/keys", { name, company_id }).then((r) =>
      json<{ id: number; name: string; key: string; note: string }>(r),
    ),
  revokeAgentKey: (id: number) =>
    send("POST", `/api/admin/agent-api/keys/${id}/revoke`, {}).then((r) =>
      json<AgentApiState>(r),
    ),
  users: () =>
    fetch("/api/admin/users").then((r) =>
      json<{ users: User[]; roles: string[] }>(r),
    ),
  addUser: (
    u: Partial<User> & {
      username: string;
      send_invite?: boolean;
      note?: string;
    },
  ) =>
    send("POST", "/api/admin/users", u).then((r) =>
      json<{ user: User } & Invite>(r),
    ),
  changeUser: (id: number, changes: Partial<User>) =>
    send("PUT", `/api/admin/users/${id}`, changes).then((r) =>
      json<{ user: User }>(r),
    ),
  invite: (id: number, note = "") =>
    send("POST", `/api/admin/users/${id}/invite`, { note }).then((r) =>
      json<Invite>(r),
    ),
  inviteAll: (note = "") =>
    send("POST", "/api/admin/users/invite-all", { note }).then((r) =>
      json<{
        invited: {
          name: string;
          email: string;
          mailed: boolean;
          mail_problem: string | null;
        }[];
      }>(r),
    ),
  sessions: () =>
    fetch("/api/admin/sessions").then((r) =>
      json<{
        sessions: {
          username: string;
          created: number;
          expires: number;
          address: string;
        }[];
      }>(r),
    ),
  audit: () =>
    fetch("/api/admin/audit").then((r) =>
      json<{
        audit: {
          time: number;
          username: string | null;
          action: string;
          detail: string | null;
        }[];
      }>(r),
    ),
  mail: () =>
    fetch("/api/admin/mail").then((r) =>
      json<{ mail: MailSettings; public_url: string; two_factor: boolean }>(r),
    ),
  twoFactor: (on: boolean) =>
    send("PUT", "/api/admin/two-factor", { on }).then((r) =>
      json<{ two_factor: boolean }>(r),
    ),
  saveMail: (m: MailSettings & { password?: string }) =>
    send("PUT", "/api/admin/mail", m).then((r) =>
      json<{ mail: MailSettings }>(r),
    ),
  testMail: (to: string) =>
    send("POST", "/api/admin/mail/test", { to }).then((r) =>
      json<{ ok: boolean }>(r),
    ),
  publicUrl: (url: string) =>
    send("PUT", "/api/admin/public-url", { url }).then((r) =>
      json<{ public_url: string }>(r),
    ),
  system: () =>
    fetch("/api/admin/system").then((r) => json<Record<string, unknown>>(r)),
  /** The mail outbox and the last send attempts (ADR-129). */
  mailOutbox: () =>
    fetch("/api/admin/mail/outbox").then((r) => json<MailOutbox>(r)),
  mailRetry: (id: number) =>
    send("POST", `/api/admin/mail/outbox/${id}/retry`).then((r) =>
      json<{ id: number; status: string }>(r),
    ),
  alertEmail: (to: string) =>
    send("PUT", "/api/admin/alert-email", { to }).then((r) =>
      json<{ alert_email: string }>(r),
    ),
};

/** Approval is the Desk's (ADR-128): "Ask for approval" sends a built cover to the Desk and
 * mails its approvers. */
export const approvals = {
  ask: (id: string) =>
    send("POST", `/api/models/${id}/approval-request`).then((r) =>
      json<{ mailed: string[]; queued?: string[]; not_mailed: string[] }>(r),
    ),
};

// ---- prices and costing (ADR-098) ---------------------------------------------------------------

export type Currency = "EUR" | "IDR";
export interface Fabric {
  code: string;
  name: string;
  colours: string;
  price: number;
  currency: Currency;
  roll_width_mm: number;
  /** across the roll for pieces, without the selvedges (ADR-159); absent: the roll's width */
  usable_width_mm?: number;
  waste_pct: number;
}
export interface Component {
  code: string;
  name: string;
  per: string;
  price: number;
  currency: Currency;
}
export interface Operation {
  code: string;
  name: string;
  per: string;
  minutes: number;
}
export interface Money {
  amount: number;
  currency: Currency;
}
export interface Channel {
  name: string;
  method: "markup" | "margin";
  pct: number;
  base: "landed" | "cost";
  rounding: string;
  vat_pct: number;
  show_vat: boolean;
  extras: {
    shipping: Money;
    duties: { mode: "pct" | "fixed"; value: number; currency?: Currency };
    packaging: Money;
  };
  fixed: Record<string, number>;
}
export type ChannelKey = "b2c" | "b2b";
export interface PriceSet {
  format_version: number;
  indicative: boolean;
  exchange: { idr_per_eur: number; date: string; note: string };
  fabrics: Fabric[];
  components: Component[];
  /** cost price = BOM + this % (ADR-158); absent: no markup */
  cost?: {
    materials_markup_pct: number;
    /** the fabric's metres from the true-shape nest, not the row layout (ADR-166) */
    fabric_nested?: boolean;
  };
  labour: {
    /** in the cost price, or the minutes as information only (ADR-158); absent: in it */
    in_cost?: boolean;
    rate: number;
    currency: Currency;
    operations: Operation[];
  };
  channels: Record<ChannelKey, Channel>;
  /** fields the owner confirmed at their documented value (no longer "placeholder") */
  confirmed?: string[];
}
export interface PriceVersion {
  version: number;
  created: number;
  username: string;
  note: string;
  from_version: number | null;
  data: PriceSet;
}
export interface PricesState {
  published: PriceVersion | null;
  current: PriceSet;
  using_defaults: boolean;
  draft: { data: PriceSet; by: string; time: number; note?: string } | null;
  draft_errors: string[];
  /** which prices the page saw (the live version and the draft): sent back as `since` */
  revision: string;
  defaults: PriceSet;
  can_edit: boolean;
  /** ids of the fields still at their "to confirm" default (costing.FIELD_KEYS) */
  placeholders: string[];
  placeholder_total: number;
  choices: {
    per: string[];
    per_label: Record<string, string>;
    currencies: Currency[];
    roundings: string[];
    methods: string[];
    bases: string[];
    duty_modes: string[];
  };
}
export interface PriceMove {
  key: string;
  name: string;
  kind: string;
  before: { cost: number; b2c: number; b2b: number };
  after: { cost: number; b2c: number; b2b: number };
  delta_b2c: number;
}
export interface CostLine {
  section: string;
  code: string;
  name: string;
  qty: number;
  unit: string;
  unit_price: number;
  currency: Currency;
  eur: number;
  idr: number;
  note: string;
}
export interface ChannelPrice {
  name: string;
  extras: { code: string; name: string; eur: number; idr: number }[];
  extras_eur: number;
  landed_eur: number;
  method: string;
  pct: number;
  base: string;
  show_vat: boolean;
  vat_pct: number;
  net_eur: number;
  vat_eur: number;
  gross_eur: number;
  shown_eur: number;
  margin_eur: number;
  margin_pct: number;
  fixed: boolean;
  accessories: Record<string, { count: number; shown_eur: number }>;
}
export interface Costing {
  name: string;
  kind: string;
  model?: string;
  product?: string;
  sizes_cm?: Record<string, unknown>;
  facts: Record<string, number>;
  fabric: { code: string; name: string };
  /** the metres came from the true-shape nest (ADR-166) */
  fabric_nested?: boolean;
  lines: CostLine[];
  fabric_eur: number;
  components_eur: number;
  labour_eur: number;
  labour_minutes: number;
  labour_in_cost?: boolean;
  /** e.g. a piece wider than the chosen fabric's roll (ADR-159) */
  warnings?: string[];
  materials_eur?: number;
  materials_markup_pct?: number;
  materials_markup_eur?: number;
  cost_eur: number;
  cost_idr: number;
  channels: Record<string, ChannelPrice>;
  exchange: { idr_per_eur: number; date: string };
  indicative: boolean;
}
export interface CostingProducts {
  models: { id: string; name: string; kind: string }[];
  /** a representative cover for the live examples */
  example: string | null;
  configurator: {
    product: string;
    label: string;
    fields: {
      key: string;
      default: number | boolean;
      min: number | null;
      max: number | null;
    }[];
  }[];
}

/** A cover's Price & shop tab (GET /api/prices/cover/<id>, ADR-126). */
export interface CoverPrices {
  model: string;
  can_edit: boolean;
  /** which prices this page saw: sent back as `since` */
  revision: string;
  calculated: boolean;
  published: {
    version: number;
    created: number;
    username: string;
    note: string;
  } | null;
  draft: {
    by: string;
    time: number;
    note?: string;
    fixed: {
      channel: string;
      key: string;
      live: number | null;
      draft: number | null;
    }[];
    other: boolean;
  } | null;
  channels: Record<
    string,
    {
      name: string;
      show_vat: boolean;
      vat_pct: number;
      /** the draft's units, when there is a draft (a typed fixed price is stored in these) */
      draft_show_vat: boolean | null;
      draft_vat_pct: number | null;
      fixed_live: number | null;
      fixed_draft: number | null;
    }
  >;
  /** the fabrics to choose from and this cover's choice, live and in the draft (ADR-159) */
  fabrics?: {
    code: string;
    name: string;
    roll_width_mm: number;
    usable_width_mm: number;
  }[];
  fabric_live?: string | null;
  fabric_draft?: string | null;
  costing: Costing | null;
  costing_draft: Costing | null;
  costing_draft_error?: string;
  shop: {
    offered: boolean;
    why_not: string | null;
    card: {
      name: string;
      category: string;
      kind: string | null;
      size_cm: number[];
      side: string | null;
      chairs: boolean | null;
      height_max?: boolean;
    } | null;
    price_list: {
      code: string;
      section: string | null;
      item: string | null;
      suitable: string | null;
      size: string | null;
      row: number | null;
      used: boolean;
    }[];
    codes: string[];
    doubts: string[];
    desk_status: string | null;
    direct: {
      price_source: "fixed" | "configurator";
      fixed_eur: number | null;
      discount_pct: number;
      delivery_note: Record<string, string>;
    };
  };
  companies?: {
    id: number;
    name: string;
    status: string;
    price_list: string;
    price_list_name: string;
    price_eur: number;
  }[];
  orders?: {
    id: number;
    created: number;
    status: string;
    total_eur: number;
    stock: boolean;
    produced_as: boolean;
    customer: string;
    b2b: boolean;
    qty: number | null;
  }[];
  quotes?: {
    id: string;
    time: number;
    where: "shop" | "b2b";
    price_eur: number | null;
    vat: "incl" | "ex";
    source: string | null;
    company_id: number | null;
  }[];
  matches?: {
    id: number;
    created: number;
    product: string;
    best_model: string | null;
    best_pct: number;
    decision: string;
    status: string;
    chosen: string | null;
    chosen_by: string | null;
  }[];
}
/** One row of All covers' price columns (GET /api/prices/list). */
export interface PriceRow {
  cost: number;
  b2c: {
    shown: number;
    margin_eur: number;
    margin_pct: number;
    fixed: boolean;
  };
  b2b: {
    shown: number;
    margin_eur: number;
    margin_pct: number;
    fixed: boolean;
  };
}

export interface PriceCheck {
  errors: string[];
  placeholders: string[];
  placeholder_total: number;
  costing: Costing | null;
  costing_error?: string;
}

export const prices = {
  state: () => fetch("/api/prices").then((r) => json<PricesState>(r)),
  /** `since`: the draft's time this page loaded (null: none); a newer draft is refused (409) */
  saveDraft: (data: PriceSet, since?: string) =>
    send(
      "PUT",
      "/api/prices/draft",
      since === undefined ? { data } : { data, since },
    ).then((r) =>
      json<{
        draft: PricesState["draft"];
        errors: string[];
        revision: string;
      }>(r),
    ),
  discard: (since?: string) =>
    send(
      "DELETE",
      since === undefined
        ? "/api/prices/draft"
        : `/api/prices/draft?since=${encodeURIComponent(since)}`,
    ).then((r) => json<unknown>(r)),
  preview: (data?: PriceSet) =>
    send("POST", "/api/prices/preview", data ? { data } : {}).then((r) =>
      json<{
        errors: string[];
        rows: PriceMove[];
        changed: number;
        total: number;
      }>(r),
    ),
  publish: (note: string, since?: string) =>
    send(
      "POST",
      "/api/prices/publish",
      since === undefined ? { note } : { note, since },
    ).then((r) => json<{ version: number; prices_changed: number }>(r)),
  versions: () =>
    fetch("/api/prices/versions").then((r) =>
      json<{ versions: PriceVersion[] }>(r),
    ),
  rollback: (v: number) =>
    send("POST", `/api/prices/rollback/${v}`).then((r) =>
      json<{ version: number }>(r),
    ),
  products: () =>
    fetch("/api/prices/products").then((r) => json<CostingProducts>(r)),
  /** a cover's Price & shop (ADR-126) */
  cover: (id: string) =>
    fetch(`/api/prices/cover/${encodeURIComponent(id)}`).then((r) =>
      json<CoverPrices>(r),
    ),
  /** one fixed price in the draft (null removes it); never publishes */
  setFixed: (
    model: string,
    channel: string,
    price: number | null,
    since: string,
  ) =>
    send("PUT", "/api/prices/draft/fixed", {
      model,
      channel,
      price,
      since,
    }).then((r) => json<{ draft: PricesState["draft"]; errors: string[] }>(r)),
  /** one cover's fabric into the draft; null: the first fabric again (ADR-159) */
  setFabric: (model: string, fabric: string | null, since: string) =>
    send("PUT", "/api/prices/draft/fabric", { model, fabric, since }).then(
      (r) => json<{ draft: PricesState["draft"]; errors: string[] }>(r),
    ),
  /** every calculated cover's cost and prices: All covers' price columns */
  list: (set: "current" | "draft") =>
    fetch(`/api/prices/list?set=${set}`).then((r) =>
      json<{
        set: string;
        rows: Record<string, PriceRow>;
        units: Record<string, { name: string; show_vat: boolean }>;
      }>(r),
    ),
  /** the page's unsaved numbers: errors, placeholders and one cover's costing under them */
  check: (
    data: PriceSet,
    what: { model?: string; product?: string; sizes?: unknown },
  ) =>
    send("POST", "/api/prices/check", { data, ...what }).then((r) =>
      json<PriceCheck>(r),
    ),
  costing: (q: Record<string, string>) =>
    fetch(`/api/prices/costing?${new URLSearchParams(q)}`).then((r) =>
      json<Costing>(r),
    ),
  /** a price list read and matched (ADR-113): a new file, or the kept upload with other choices */
  importLook: (file: File | null, opts: PriceImportOptions) => {
    const form = new FormData();
    if (file) form.append("file", file);
    form.append("upload", opts.upload ?? "");
    form.append("channel", opts.channel);
    form.append("incl_vat", opts.incl_vat);
    form.append("price_column", opts.price_column ?? "");
    form.append("id_columns", (opts.id_columns ?? []).join("\n"));
    return fetch("/api/prices/import", { method: "POST", body: form }).then(
      (r) => json<PriceImportReport>(r),
    );
  },
  /** the chosen prices into the draft; the server matches the list again */
  importApply: (
    opts: PriceImportOptions & {
      exclude: string[];
      picks: { index: number; id: string }[];
    },
  ) =>
    send("POST", "/api/prices/import/apply", opts).then((r) =>
      json<{
        count: number;
        note: string;
        errors: string[];
        draft: PricesState["draft"];
      }>(r),
    ),
};

export interface PriceImportOptions {
  upload?: string;
  channel: ChannelKey;
  /** "auto" (the header decides; incl. when it says nothing), "true", "false" */
  incl_vat: string;
  price_column?: string;
  id_columns?: string[];
}
export type ImportConfidence = "exact" | "probable";
export interface PriceImportTarget {
  id: string;
  name: string;
  kind: string;
  code: string;
  calculated: boolean;
  confidence: ImportConfidence;
  why: string;
  stored?: number;
  shown_incl?: number;
  shown_ex?: number;
  current: { incl: number; ex: number; fixed: boolean } | null;
  in_draft?: number;
  chosen: boolean;
  conflict?: boolean;
  dropped?: string;
  same_as?: number;
}
export interface PriceImportRow {
  index: number;
  sheet: string;
  line: number;
  label: string;
  cells: Record<string, string>;
  price_raw: string;
  price_given: number | null;
  status: "exact" | "probable" | "ambiguous" | "none" | "no_price";
  note: string;
  targets: PriceImportTarget[];
  candidates: {
    id: string;
    name: string;
    kind: string;
    code: string;
    why: string;
  }[];
}
export interface PriceImportReport {
  upload: string;
  file: string;
  channel: ChannelKey;
  channel_name: string;
  channel_shows_vat: boolean;
  vat_pct: number;
  incl_vat: boolean;
  vat_hint: boolean | null;
  price_column: string;
  price_columns: string[];
  id_columns: string[];
  columns: string[];
  rows: PriceImportRow[];
  counts: Record<string, number>;
  conflicts: {
    id: string;
    name: string;
    rows: { index: number; line: number; label: string; price_given: number }[];
  }[];
  chosen: number;
  covers: { id: string; name: string; kind: string; code: string }[];
}

/** The Cutting file view (ADR-147): cut.dxf drawn on the server, never the DXF itself. */
export interface CutEdge {
  length_mm: number;
  a: [number, number];
  b: [number, number];
  mid: [number, number];
}
export interface CutPiece {
  index: number;
  name: string;
  label_mm: number | null; // the height of the name in the DXF
  size_mm: [number, number];
  box: [number, number, number, number]; // x0 y0 x1 y1 in the drawing's millimetres (y down)
  centre: [number, number];
  area_m2: number;
  perimeter_mm: number;
  openings: number;
  edges: CutEdge[];
  texts: string[];
}
export interface CutMeta {
  model_id: string;
  revision: number | null;
  fingerprint: string;
  sheet_mm: [number, number];
  band_mm: number;
  approved: boolean;
  watermark: boolean;
  watermark_text: string | null;
  downloadable?: boolean;
  layers: {
    cut: number;
    pen: number;
    other: number;
    texts: number;
    names: string[];
  };
  loose_cut: number;
  skipped: Record<string, number>;
  pieces: CutPiece[];
}
export type CutStatus =
  "added" | "removed" | "size" | "outline" | "pen" | "same";
export interface CutDiffRow {
  name: string;
  a: number | null;
  b: number | null;
  status: CutStatus;
  before_mm: [number, number] | null;
  after_mm: [number, number] | null;
  texts_added?: string[];
  texts_removed?: string[];
  openings?: [number, number];
}
export interface CutDiff {
  from: number;
  to: number | null;
  same_file: boolean;
  cut_same: boolean;
  pen_only: boolean;
  counts: Record<CutStatus, number>;
  pieces: CutDiffRow[];
}
const revQ = (revision: number | null | undefined) =>
  revision == null ? "" : `?revision=${revision}`;
export const cutview = {
  meta: (id: string, revision?: number | null) =>
    fetch(`/api/models/${id}/cutview${revQ(revision)}`).then((r) =>
      json<CutMeta>(r),
    ),
  /** The drawing as text (put into the page, so its layers can be switched). */
  svg: async (id: string, revision: number | null | undefined, fp: string) => {
    const q = revQ(revision);
    const r = await fetch(
      `/api/models/${id}/cutview.svg${q}${q ? "&" : "?"}v=${fp}`,
    );
    if (!r.ok) await json(r);
    return r.text();
  },
  diff: (id: string, a: number, b: number | null) =>
    fetch(`/api/models/${id}/cutview/diff?a=${a}&b=${b ?? "current"}`).then(
      (r) => json<CutDiff>(r),
    ),
};
