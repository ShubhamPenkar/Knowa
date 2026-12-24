/** Pick one of a file's columns. A guess may join two, such as "First name + Last name". */
export default function ChooseColumn({ id, columns, value, onChange, empty }) {
  const joined = value && !columns.includes(value) ? [value] : []
  return (
    <select id={id} className="input" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{empty}</option>
      {[...joined, ...columns].map((c) => (
        <option key={c} value={c}>{c}</option>
      ))}
    </select>
  )
}

export const NAME_HINT = 'Only your team sees names. Knowa never predicts from them or sends them to AI.'
