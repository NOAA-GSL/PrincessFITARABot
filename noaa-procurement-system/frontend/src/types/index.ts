// Intake data types
export interface IntakeData {
  id: string;
  pr_number: string;
  pr_title: string;
  procurement_type: ProcurementType;
  estimated_value: number;
  funding_source?: string;
  program_office?: string;
  requester_name?: string;
  requester_email?: string;
  requester_phone?: string;
  description: string;
  technical_requirements?: string;
  delivery_requirements?: string;
  period_of_performance?: string;
  special_instructions?: string;
  is_508_compliant: boolean;
  is_cloud_service: boolean;
  requires_fisma: boolean;
  fisma_level?: FISMALevel;
  requires_security_review: boolean;
  is_sole_source: boolean;
  sole_source_justification?: string;
  created_at: string;
  updated_at: string;
  status: IntakeStatus;
}

export type ProcurementType =
  | 'software_license'
  | 'saas_subscription'
  | 'hardware'
  | 'professional_services'
  | 'maintenance'
  | 'other';

export type FISMALevel = 'low' | 'moderate' | 'high';

export type IntakeStatus =
  | 'draft'
  | 'in_progress'
  | 'pending_quotes'
  | 'pending_review'
  | 'approved'
  | 'completed';

// Quote types
export interface Quote {
  id: string;
  intake_id: string;
  filename: string;
  file_path: string;
  uploaded_at: string;
  analyzed: boolean;
  extracted_data?: ExtractedQuoteData;
}

export interface ExtractedQuoteData {
  vendor_name?: string;
  vendor_address?: string;
  quote_number?: string;
  quote_date?: string;
  valid_until?: string;
  line_items: LineItem[];
  subtotal?: number;
  tax?: number;
  shipping?: number;
  total: number;
  payment_terms?: string;
  delivery_terms?: string;
  warranty_info?: string;
  raw_text?: string;
}

export interface LineItem {
  item_number?: string;
  description: string;
  manufacturer?: string;
  part_number?: string;
  quantity: number;
  unit_price: number;
  extended_price: number;
}

// Package types
export interface Package {
  id: string;
  intake_id: string;
  created_at: string;
  status: PackageStatus;
  documents: GeneratedDocument[];
  download_url?: string;
}

export type PackageStatus =
  | 'pending'
  | 'generating'
  | 'completed'
  | 'failed';

export interface GeneratedDocument {
  name: string;
  type: DocumentType;
  path: string;
  generated_at: string;
}

export type DocumentType =
  | 'igce'
  | 'statement_of_need'
  | 'brand_justification'
  | 'sole_source_justification'
  | 'section_508_checklist'
  | 'noaalink_worksheet'
  | 'itia'
  | 'fitara_checklist'
  | 'package_zip';

// API response types
export interface ApiResponse<T> {
  data?: T;
  error?: string;
  message?: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

// Wizard step types
export interface WizardStep {
  id: string;
  title: string;
  description: string;
  isComplete: boolean;
  isActive: boolean;
}

// Form field types for the wizard
export interface FormField {
  name: string;
  label: string;
  type: 'text' | 'textarea' | 'number' | 'select' | 'checkbox' | 'file';
  required: boolean;
  options?: { value: string; label: string }[];
  placeholder?: string;
  helpText?: string;
}
