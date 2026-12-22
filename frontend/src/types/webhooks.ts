import type { DecimalStr, IsoDate, IsoDateTime } from './api'

export type WebhookProvider = 'razorpay_enach' | 'cashfree_autocollect' | 'lms_webhook'
export type WebhookEventType =
  | 'EMI_DEBIT_SUCCESS'
  | 'NACH_BOUNCE'
  | 'FEE_CHARGED'
  | 'RATE_RESET'
  | 'PREPAYMENT'

export interface ENachWebhookPayload {
  portfolio_id?: string
  loan_id: string
  provider: WebhookProvider
  event_type: WebhookEventType
  correlation_id: string
  reference_id: string
  event_date: IsoDate
  amount: DecimalStr
  currency?: string
  bounce_reason_code?: string | null
  gst_amount?: DecimalStr | null
  umrn?: string | null
  notes?: string | null
}

export interface WebhookIngestResponse {
  status: 'INGESTED' | 'DUPLICATE_IGNORED'
  event_uid: string
  loan_id: string
  portfolio_id: string
  provider: string
  event_type: string
  correlation_id: string
  reference_id: string
  event_date: IsoDate
  amount: DecimalStr
  gst_amount: DecimalStr | null
  total_amount_with_gst: DecimalStr
  currency: string
  bounce_reason_code: string | null
  umrn_token: string | null
  created_at: IsoDateTime
}

export interface WebhookEventListResponse {
  loan_id: string | null
  total: number
  events: WebhookIngestResponse[]
}

export interface SimulateBatchRequest {
  loan_id: string
  portfolio_id?: string
  provider?: WebhookProvider
  emi_amount?: DecimalStr
  bounce_penalty?: DecimalStr
  gst_rate_pct?: DecimalStr
  event_date?: IsoDate
}

export interface SimulateBatchResponse {
  loan_id: string
  ingested_count: number
  duplicate_ignored_count: number
  results: WebhookIngestResponse[]
}
