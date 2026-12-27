import type { SummaryField } from './api'
import { fieldByKey } from './fields'
import KeyNumberTile from './KeyNumberTile'

type Props = { fields: SummaryField[]; keys: readonly string[]; details?: Record<string, string> }

const NO_DETAILS: Record<string, string> = {}

/** Key-number tiles in a grid: one column on a phone, two from 640 px, three from 1024 px. */
export default function TileGrid({ fields, keys, details = NO_DETAILS }: Props) {
  const shown = keys.map((key) => fieldByKey(fields, key)).filter((field): field is SummaryField => field !== null)
  return (
    <div data-tiles className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {shown.map((field) => (
        <KeyNumberTile key={field.key} field={field} detail={details[field.key] ?? ''} />
      ))}
    </div>
  )
}
