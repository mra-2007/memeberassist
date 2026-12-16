/** Staff analytics: fixed report templates served by /api/analytics. */

export type ColumnKind = 'number' | 'money' | 'percent' | 'days' | 'text'

export interface ReportColumn {
  key: string
  label: string
  kind: ColumnKind
}

export interface ReportParam {
  name: string
  kind: 'choice' | 'int'
  description: string
  default: string | number
  choices?: string[]
  minimum?: number | null
  maximum?: number | null
}

export interface ReportTemplate {
  id: string
  title: string
  description: string
  params: ReportParam[]
  columns: ReportColumn[]
  chart: { label: string; value: string }
}

export type ReportValue = string | number | null

export interface ReportResult extends ReportTemplate {
  template: string
  values: Record<string, string | number>
  rows: Record<string, ReportValue>[]
  synthetic_data: boolean
}

export interface TemplatesResponse {
  templates: ReportTemplate[]
  synthetic_data: boolean
}

export type AskResponse =
  | { matched: true; chosen_by: string; report: ReportResult }
  | { matched: false; chosen_by: string; reason: string }
