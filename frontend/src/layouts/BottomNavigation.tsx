import { matchPath, NavLink, useLocation } from 'react-router-dom'

import { tabNavigation } from './tabNavigation'

/** NavLink keeps the highlighted tab in sync with deep links and browser history. */
export function BottomNavigation() {
  const { pathname } = useLocation()
  const activeIndex = tabNavigation.findIndex(({ to }) => matchPath(to, pathname))

  return (
    <nav aria-label="主要导航" className="tab-dock relative z-20 mx-auto grid shrink-0 grid-cols-4 rounded-full">
      {activeIndex >= 0 && (
        <span
          aria-hidden="true"
          className="tab-indicator pointer-events-none absolute inset-0 rounded-full bg-(--tab-selected)"
          style={{ transform: `translateX(${activeIndex * 100}%)` }}
        />
      )}
      {tabNavigation.map(({ iconPath, label, to }) => (
        <NavLink
          key={to}
          end
          to={to}
          className={({ isActive }) => [
            'relative flex min-h-11 flex-col items-center justify-center gap-0.5 rounded-full text-xs leading-[15px] transition-colors duration-150',
            isActive ? 'font-semibold text-primary' : 'font-medium hover:bg-(--tab-hover)',
          ].join(' ')}
        >
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor" className="size-6">
            <path fillRule="evenodd" d={iconPath} />
          </svg>
          {label}
        </NavLink>
      ))}
    </nav>
  )
}
