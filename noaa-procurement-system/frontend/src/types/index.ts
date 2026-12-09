// Generated to mirror the backend Pydantic models in
// noaa-procurement-system/backend/app/models/.
// Keep in sync with backend changes.

export type ContractType = 'FFP' | 'CPFF' | 'TM';
/** Service or supply. A service has a period of performance; a supply has a delivery date. */
export type RequirementKind = 'service' | 'supply';

export type IntakeStatus = 'draft' | 'complete' | 'generated';

/**
 * What a procurement's package is priced from. "vendor_quote" is a deliberate,
 * labelled opt-out of the independent estimate, honoured only where price
 * research is manual. Mirrors backend/app/models/intake.py.
 */
export type IntakePriceBasis = 'independent_estimate' | 'vendor_quote';

/**
 * What a package's documents were priced from. "partly_vendor_quote": some
 * lines took the quote's price because research found no independent one.
 */
export type PackagePriceBasis = IntakePriceBasis | 'partly_vendor_quote';

export interface IntakeData {
  // Required (set on create)
  requisition_number: string;
  procurement_name: string;
  contract_type: ContractType;
  requirement_kind: RequirementKind;
  /** Why the kind was suggested; null once the person chose it. */
  requirement_kind_reason?: string | null;

  /** Set by the server; never sent back on update. */
  owner_email?: string | null;
  purchase_path?: 'micropurchase' | 'over_micropurchase' | null;
  return_url?: string | null;

  // Wizard progress (1..5): Intake, Items, Estimate, Compliance, Generate
  current_step?: number;

  // Contact information
  contact_name?: string | null;
  contact_phone?: string | null;
  contact_email?: string | null;
  office?: string | null;
  field_delegate?: string | null;

  // Quote reference
  quote_file?: string | null;
  quote_id?: string | null;

  // Period of performance
  base_year_start?: string | null;
  base_year_end?: string | null;
  option_years?: number | null;
  no_period_of_performance?: boolean | null;
  // NOAALink "type of requirement" categories: any of "Software", "Hardware",
  // "Services", "SMS". Empty/unset -> backend infers smart defaults.
  noaalink_categories?: string[] | null;

  // Cost. Derived from the intake's estimate by the backend when one exists, or from the quote total while opted out.
  estimated_value?: string | null;
  price_basis?: IntakePriceBasis | null;
  delivery_schedule?: string | null;

  // Compliance
  is_it_purchase?: boolean | null;
  /** Outside checklist items marked provided, by item key. Managed by PATCH /intake/{id}/checklist/{key}. */
  checklist_provided?: Record<string, ProvidedMark>;
  // Sourcing (FAR Part 8). A reason says why the value was suggested; null once the person set it.
  psc_code?: string | null;
  psc_code_reason?: string | null;
  naics_code?: string | null;
  naics_code_reason?: string | null;
  salient_characteristics?: string[] | null;
  salient_characteristics_reason?: string | null;
  checked_agency_inventory?: boolean;
  checked_excess_property?: boolean;
  section_508_applicable?: boolean | null;
  // "1" = component/internal replacement part; "2" = no controls under 508 standards.
  section_508_not_applicable_reason?: string | null;
  ict_item_name?: string | null;
  system_name?: string | null;
  faaps_number?: string | null;
  itia_number?: string | null;
  fisma_id?: string | null;

  // Time
  time_constraint?: string | null;

  // Renewal/Sole source
  is_renewal?: boolean | null;
  is_sole_source?: boolean | null;
  sole_source_rationale_type?: string | null;
  sole_source_rationale?: string | null;

  // Generated content
  purpose?: string | null;
  background?: string | null;
  technical_specifications?: string | null;
  special_requirements?: string | null;
  basis_of_estimate?: string | null;

  // FITARA-specific
  existing_itia_number?: string | null;
  itia_expiration_date?: string | null;
  itia_approved_limit?: string | null;
  federal_acquisition_cert?: string | null;
  ecpic_business_case?: string | null;
  non_it_description?: string | null;
  it_description?: string | null;
  mission_purpose?: string | null;
  life_cycle_it_total?: string | null;
  life_cycle_non_it_total?: string | null;
  acquisition_strategy?: string | null;
  requires_new_fisma?: boolean | null;
  it_cost_breakdown?: string | null;
  shared_service?: string | null;
  fitara_comment?: string | null;
  ird_number?: string | null;
}

export interface IntakeResponse {
  id: string;
  requisition_number: string;
  procurement_name: string;
  status: string; // backend free-form string today; "draft" | "complete" | "generated"
  data: IntakeData;
  created_at: string;
  updated_at: string;
}

export interface IntakeListResponse {
  intakes: IntakeResponse[];
  total: number;
  page: number;
  per_page: number;
}

// Quote types ----------------------------------------------------------------

export interface LineItem {
  description: string;
  quantity: number;
  unit_price: number;
  total: number;
  part_number?: string | null;
}

export interface ExtractedQuoteData {
  quote_number?: string | null;
  vendor_name?: string | null;
  product_name?: string | null;
  product_description?: string | null;
  quote_date?: string | null;
  valid_until?: string | null;
  total_amount?: number | null;
  currency: string;
  line_items: LineItem[];
  period_start?: string | null;
  period_end?: string | null;
  requirement_kind?: RequirementKind | null;
  requirement_kind_reason?: string | null;
  terms_and_conditions?: string | null;
  confidence_score: number;
  raw_text?: string | null;
}

export interface QuoteUploadResponse {
  id: string;
  filename: string;
  file_size: number;
  mime_type: string;
  upload_path: string;
  status: string; // "uploaded" | "analyzing" | "analyzed" | "error"
}

export interface QuoteAnalysisResponse {
  quote_id: string;
  status: string;
  extracted_data?: ExtractedQuoteData | null;
  llm_provider?: string | null;
  processing_time_ms?: number | null;
  error_message?: string | null;
  intake_id?: string | null;
  filename?: string | null;
  file_size?: number | null;
  uploaded_at?: string | null;
}

export interface QuoteListResponse {
  quotes: QuoteAnalysisResponse[];
  total: number;
}

// Estimate types -------------------------------------------------------------
// Mirrors backend/app/models/estimate.py.

export type SourceType =
  | 'gsa_advantage'
  | 'manufacturer_list'
  | 'manufacturer_quote'
  | 'commercial_catalog'
  | 'prior_purchase'
  | 'other';

export type PriceBasis = 'median' | 'override' | 'unsourced' | 'vendor_quote';

export type ResearchStatus = 'idle' | 'running' | 'done' | 'failed';

export interface PriceSourceInput {
  source_type: SourceType;
  name: string;
  reference: string;
  unit_price: number;
  as_of_date: string; // ISO date
  note?: string | null;
}

export interface PriceSource extends PriceSourceInput {
  id: string;
  found_by: 'user' | 'agent';
}

export interface EstimateLineInput {
  description: string;
  part_number?: string | null;
  manufacturer?: string | null;
  quantity: number;
}

export interface EstimateLineUpdate extends Partial<EstimateLineInput> {
  manual_unit_price?: number | null;
  manual_note?: string | null;
}

export interface EstimateLine extends EstimateLineInput {
  id: string;
  sources: PriceSource[];
  manual_unit_price?: number | null;
  manual_note?: string | null;
  // Agent research. Written by the backend only.
  research_status: ResearchStatus;
  research_started_at: string | null;
  /** Identifies the research run the line is waiting on or last finished. */
  research_run_id: string | null;
  /** Why research ended with no sources, or why it failed. */
  research_note: string | null;
  /** Google's search-suggestions HTML, shown with agent-found sources. */
  research_search_suggestions: string | null;
  /** Which item of the seeded quote this line came from; null for a line added by hand. */
  quote_item_index: number | null;
  /** The quote's unit price, once applied because research found no independent price. */
  quote_unit_price: number | null;
  // Computed by the backend
  /** Median of the source prices, whether or not it has been overridden. */
  suggested_unit_price: number | null;
  selected_unit_price: number | null;
  price_basis: PriceBasis | null;
  extended_price: number | null;
  priced: boolean;
  /** The line's source prices are far enough apart that one is probably for a different item. */
  sources_disagree: boolean;
  /** The quote's unit price, offered when research has come up short; null otherwise. */
  quote_price_offer: number | null;
}

export interface EstimateResponse {
  intake_id: string;
  lines: EstimateLine[];
  seeded_from_quote_id?: string | null;
  created_at: string;
  updated_at: string;
  /** Counts writes to the estimate: a higher revision is a later state. */
  revision: number;
  base_year_total: number;
  ready: boolean;
}

export interface EstimateSeedRequest {
  quote_id?: string | null;
  replace?: boolean;
}

export interface ResearchRequest {
  /** Omit to research every line that qualifies. */
  line_ids?: string[];
  /** Research again a line that already has agent-found sources. */
  force?: boolean;
}

// Checklist types --------------------------------------------------------------
// Mirrors backend/app/models/checklist.py.

export interface ProvidedMark {
  note?: string | null;
  provided_at: string;
}

export type ChecklistSource = 'generated' | 'external';

export type ChecklistStatus =
  | 'will_generate'
  | 'generated'
  | 'missing'
  | 'not_applicable'
  | 'needed'
  | 'provided';

export interface ChecklistEntry {
  key: string;
  title: string;
  source: ChecklistSource;
  applies: boolean;
  reason?: string | null;
  status: ChecklistStatus;
  document_name?: string | null;
  download_url?: string | null;
  note?: string | null;
  provided_at?: string | null;
}

export interface ChecklistPreviewResponse {
  entries: ChecklistEntry[];
}

export interface ChecklistProvidedRequest {
  provided: boolean;
  note?: string | null;
}

// Package types --------------------------------------------------------------

export type PackageStatus =
  | 'pending'
  | 'generating'
  | 'completed'
  | 'failed'
  | 'validated';

export interface GeneratedDocument {
  name: string;
  filename: string;
  file_type: string; // "xlsx" | "docx" | "pdf" | "md"
  file_size: number;
  download_url: string;
  generated_at: string;
}

export interface PackageGenerateRequest {
  intake_id: string;
  convert_to_pdf?: boolean;
}

export interface PackageResponse {
  id: string;
  intake_id: string;
  requisition_number: string;
  procurement_name: string;
  status: PackageStatus;
  documents: GeneratedDocument[];
  validation_passed?: boolean | null;
  validation_issues: string[];
  validation_warnings: string[];
  created_at: string;
  completed_at?: string | null;
  download_url?: string | null;

  // Summary fields populated by GET /packages: vendor from the linked quote,
  // total from the estimate as it stood when the package was generated.
  vendor_name?: string | null;
  total_amount?: number | null;
  // What the documents were priced from; packages generated before the
  // estimate opt-out existed have none recorded.
  price_basis?: PackagePriceBasis | null;
  /** Checklist as it stood at generation, with the intake's ticks merged on read. null for older packages. */
  checklist?: ChecklistEntry[] | null;
  /** The package was generated again and that failed: what is shown is the earlier package, unchanged. */
  last_attempt_failed?: boolean;
  last_attempt_at?: string | null;
  /** The package is being generated again: what is shown is still the earlier package, until the new one replaces it. */
  regenerating?: boolean;
}

export interface PackageListResponse {
  packages: PackageResponse[];
  total: number;
  page: number;
  per_page: number;
}

// ----- Defaults (Settings) -----

export interface OfficeDefaults {
  name: string;
  abbreviation: string;
  line_office: string;
  fisma_id: string;
}

export interface ContactDefaults {
  name: string;
  title: string;
  phone: string;
  email: string;
}

export type SolicitationProcedures =
  | 'SIMPLIFIED ACQUISITION'
  | 'FAR PART 12'
  | 'FAR PART 15';

export interface IaaAttachmentBDefaults {
  poc_name: string;
  poc_email: string;
  ppa_title: string;
  fy25_carryover: 'Yes' | 'No';
  bil_ira_funds: 'Yes' | 'No';
  solicitation_procedures: SolicitationProcedures;
  protech_nmits: 'Yes' | 'No';
  statutory_requirement: string;
  maintain_improve_operations: string;
}

export interface ItiaDefaults {
  default_number: string;
  threshold_usd: number;
}

export interface Defaults {
  office: OfficeDefaults;
  contacts: {
    task_manager: ContactDefaults;
    requisitioner: ContactDefaults;
    other_poc: ContactDefaults;
    isso: ContactDefaults;
    itso: ContactDefaults;
  };
  iaa_attachment_b: IaaAttachmentBDefaults;
  itia: ItiaDefaults;
}

// ----- Health -----

export interface HealthResponse {
  status: string;
  version: string;
  environment: string;
  checks: Record<string, boolean>;
  llm_provider: string;
  /** 'agent' when the backend can research prices itself. */
  research_mode: 'agent' | 'manual';
}

export type SourcingCheckKey = 'sam_manufacturer' | 'sam_vendor';
export type SourcingCheckStatus = 'idle' | 'running' | 'done' | 'failed' | 'skipped';

export interface SamEntity {
  legal_name: string;
  dba_name?: string | null;
  uei: string;
  registration_status?: string | null;
  expiration_date?: string | null;
  /** NAICS codes for which SAM marks the company a small business. */
  small_naics: string[];
}

export interface SamFinding {
  match: 'registered' | 'ambiguous' | 'not_found';
  candidates: SamEntity[];
}

export interface SourcingDecision {
  kind: 'sam_pick' | 'noted';
  /** For sam_pick: the chosen registration; null for "none of these". */
  uei?: string | null;
  comment?: string | null;
  decided_at: string;
}

export interface SourcingCheck {
  status: SourcingCheckStatus;
  run_id?: string | null;
  started_at?: string | null;
  checked_at?: string | null;
  note?: string | null;
  sam?: SamFinding | null;
  decision?: SourcingDecision | null;
}

export interface SourcingEntry {
  id: string;
  subject: 'line' | 'vendor';
  line_id?: string | null;
  vendor_name?: string | null;
  /** Three positions: [description, part number, manufacturer]; [vendor, '', ''] for a vendor. */
  item: string[];
  checks: Partial<Record<SourcingCheckKey, SourcingCheck>>;
}

export interface SourcingResponse {
  intake_id: string;
  entries: SourcingEntry[];
  created_at: string;
  updated_at: string;
  revision: number;
  warnings: string[];
  sam_configured: boolean;
  /** True while codes are being suggested in the background. */
  suggestion_pending: boolean;
  /** The intake's updated_at when this was computed; null when unknown. */
  intake_updated_at: string | null;
}

export interface SourcingDecisionRequest {
  kind: SourcingDecision['kind'];
  uei?: string | null;
  comment?: string | null;
}
