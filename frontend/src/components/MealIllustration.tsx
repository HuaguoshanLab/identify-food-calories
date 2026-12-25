/** Decorative artwork only — no example calories or inferred meal data. */
export function MealIllustration({ className }: { className?: string }) {
  return (
    <svg aria-hidden="true" className={className} viewBox="0 0 320 202" fill="none" strokeLinecap="round" strokeLinejoin="round">
      <ellipse cx="153" cy="173" rx="98" ry="12" fill="#235e43" opacity=".1" />
      <g stroke="#255d49" strokeWidth="3">
        <path d="M195 94 284 18M212 97l86-62" strokeWidth="5" />
        <path d="m276 25 9-8m3 25 11-8" stroke="#dd8a49" strokeWidth="5" />
        <ellipse cx="151" cy="104" rx="95" ry="46" fill="#fffbeb" />
        <path d="M107 92Q76 85 84 65q4-10 16-8-5-23 16-21 12 0 16 16 16-18 26 0 6 12-10 29" fill="#57a16b" />
        <path d="m139 86-24-34m11 16 1-13m-4 16-19-4" strokeWidth="2.4" />
        <path d="M144 68q5-24 24-16 15-9 30 6 22-1 23 16 17 0 10 24l-67 18Z" fill="#fffdf7" />
        <path d="m174 63 4 2m9-4 3 4m17 1-5 1m19 15 3 2" stroke="#dbcdac" />
        <g transform="rotate(-17 168 87)">
          <rect x="127" y="70" width="87" height="44" rx="10" fill="#f68c63" />
          <path d="M142 72q0 18 15 29m1-29q3 16 15 28m2-27q3 13 15 25m2-25q2 9 12 18" stroke="#ffe3bf" strokeWidth="5" />
        </g>
        <path d="M76 105c-11-12 3-32 19-32 5-19 43-15 48 2 23 9 14 41-3 44l-45 3Z" fill="#fffdf7" />
        <circle cx="116" cy="91" r="19" fill="#ffbd40" stroke="#de8730" />
        <path d="M105 89q1-7 9-9" stroke="#fff0ab" strokeWidth="4" />
        <circle cx="79" cy="104" r="15" fill="#ec6845" />
        <path d="m70 95 7 3 6-7m-6 7 1 6" strokeWidth="2.5" />
        <path d="M137 125q29-58 64-18 8-22 26-11 13 11-8 26" fill="#8dc577" />
        <path d="M159 116q27-35 42-9m-20 15q26-31 36-10" stroke="#f0ec9d" strokeWidth="6" />
        <path d="M115 154v16q37 12 71 0v-16" fill="#225644" />
        <path d="M56 104c9 82 176 90 190 0-41 29-149 29-190 0Z" fill="#287259" />
        <path d="M61 110c38 32 145 34 181 0" stroke="#f7e8b6" strokeWidth="5" />
        <path d="M91 132q9 11 26 15" stroke="#60a887" strokeWidth="5" />
      </g>
      <g fill="#efa637">
        <path d="M60 40q1 13 12 14-11 1-12 13-2-12-13-13 11-1 13-14ZM256 118q2 10 10 11-8 1-10 11-1-10-9-11 8-1 9-11Z" />
        <circle cx="79" cy="32" r="3" /><circle cx="270" cy="106" r="3" />
      </g>
      <path d="M35 102q2-9 10-15m-1 24 3-5m211 40 9-5" stroke="#609977" strokeWidth="3" />
    </svg>
  )
}
