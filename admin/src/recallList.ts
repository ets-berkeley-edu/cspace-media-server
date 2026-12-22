/**
 * What the recall preview shows and sends (MON-118): the Media records to recall, in the order of the admin's list, with
 * the ones chosen for a shared number after them; what isn't recalled, and why; and how the list sorts.
 */
import type {RecallConfirm, RecallSummary, SharedRecord} from '@/api'
import {kindWord} from '@/words'

export interface Row {
  media_csid: string
  blob_csids: string[]
  kind: string | null
  gave: string[] // as the admin gave them; a CSID cut out of a path is still the CSID here
  number: string | null
  matches: number | null
  number_read: boolean
}

/** One already recalled, already in the list by its CSID, or without a file can't be chosen. */
export function canChoose(r: SharedRecord): boolean {
  return !r.recalled && !r.in_list && r.blob_csids.length > 0
}

export function rowsOf(summary: RecallSummary, picks: Set<string>): Row[] {
  return [
    ...summary.records.filter(r => !r.recalled).map(r => ({
      media_csid: r.media_csid, blob_csids: r.blob_csids, kind: r.kind, gave: r.entered,
      number: r.identification_number, matches: r.number_matches, number_read: r.number_read
    })),
    ...summary.shared.flatMap(s => s.records.filter(r => canChoose(r) && picks.has(r.media_csid)).map(r => ({
      media_csid: r.media_csid, blob_csids: r.blob_csids, kind: r.kind, gave: [s.number],
      number: s.number, matches: s.matches, number_read: true
    })))
  ]
}

export interface Skipped {
  entry: string
  message: string
  recalled: boolean // already recalled: its CSID opens Media look up
}

export function skippedOf(summary: RecallSummary): Skipped[] {
  return [
    ...summary.not_found.map(n => ({entry: n.csid, message: n.message, recalled: false})),
    ...summary.records.filter(r => r.recalled).map(r => ({entry: r.entered[0], message: 'Already recalled.', recalled: true}))
  ]
}

/** The shared numbers with records to choose, none of them chosen yet. */
export function undecidedOf(summary: RecallSummary, picks: Set<string>): string[] {
  return summary.shared
    .filter(s => s.records.some(canChoose) && !s.records.some(r => canChoose(r) && picks.has(r.media_csid)))
    .map(s => s.number)
}

/**
 * What confirming sends: Serena searches each number again, and recalls nothing if its records aren't those shown here.
 * A number whose one record was already recalled has nothing chosen.
 */
export function confirmBody(text: string, reason: string, summary: RecallSummary, picks: Set<string>): RecallConfirm {
  return {
    text,
    reason,
    numbers: [
      ...summary.records.filter(r => r.given_number).map(r => ({
        number: r.given_number as string, shown: [r.media_csid], chosen: r.recalled ? [] : [r.media_csid]
      })),
      ...summary.shared.map(s => ({
        number: s.number,
        shown: s.records.map(r => r.media_csid),
        chosen: s.records.filter(r => canChoose(r) && picks.has(r.media_csid)).map(r => r.media_csid)
      }))
    ],
    to_recall: rowsOf(summary, picks).map(r => r.media_csid)
  }
}

export type SortKey = 'gave' | 'number' | 'media' | 'blob' | 'kind'
export interface Sort {
  key: SortKey | null
  desc: boolean
}

const COLLATE = new Intl.Collator('en', {numeric: true, sensitivity: 'base'}) // 1-9 before 1-10
const VALUES: Record<SortKey, (r: Row) => string> = {
  gave: r => r.gave[0] || '',
  number: r => r.number || '',
  media: r => r.media_csid,
  blob: r => r.blob_csids[0] || '',
  kind: r => kindWord(r.kind)
}

/** Equal values keep the list's order, whichever way it sorts. */
export function sorted(rows: Row[], sort: Sort): Row[] {
  const value = sort.key && VALUES[sort.key]
  return value ? [...rows].sort((a, b) => (sort.desc ? -1 : 1) * COLLATE.compare(value(a), value(b))) : rows
}

/** A heading's next click: ascending, then descending, then back to the list's own order. */
export function nextSort(sort: Sort, key: SortKey): Sort {
  return sort.key !== key ? {key, desc: false} : sort.desc ? {key: null, desc: false} : {key, desc: true}
}

/** The admin's, until the dialog is opened again: how the list sorts, its height (0: its shortest), "You gave"'s width. */
export interface ListView {
  sort: Sort
  height: number
  gaveWidth: number | 'narrowest' | 'widest'
}
