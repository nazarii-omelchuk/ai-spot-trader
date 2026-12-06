import type { SVGProps } from 'react'

const paths = {
  grid: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  wallet: 'M20 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0 0 4h15v14H5a2 2 0 0 1-2-2V5 M20 11h-6v6h6 M17 14h.01',
  history: 'M3 11a9 9 0 1 1 2.7 7 M3 4v7h7 M12 7v5l3 2',
  scan: 'M8 3H3v5 M16 3h5v5 M21 16v5h-5 M8 21H3v-5 M7 12h10 M12 7v10',
  flask: 'M9 3h6 M10 3v6L4 19a1.3 1.3 0 0 0 1 2h14a1.3 1.3 0 0 0 1-2L14 9V3 M7 15h10',
  chart: 'M4 3v17h17 M8 15l4-5 4 2 5-7',
  settings:
    'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M9 3h6l1 3 3 1 3 5-2 3v3l-5 3-3-1-3 1-5-3v-3l-2-3 3-5 3-1z',
  'arrow-up-right': 'M6 18 18 6 M6 6h12v12',
  'arrow-right': 'M4 12h16 M14 6l6 6-6 6',
  'chevron-right': 'm9 5 7 7-7 7',
  'chevron-down': 'm6 9 6 6 6-6',
  refresh: 'M20 7a9 9 0 0 0-15-1L2 9 M2 3v6h6 M4 17a9 9 0 0 0 15 1l3-3 M22 21v-6h-6',
  play: 'm8 4 12 8-12 8z',
  pause: 'M8 5v14 M16 5v14',
  shield: 'm12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z M8 12l3 3 5-6',
  activity: 'M2 12h5l3-8 4 16 3-8h5',
  logout: 'M9 4H4v16h5 M9 12h12 M16 7l5 5-5 5',
  menu: 'M4 6h16 M4 12h16 M4 18h16',
  close: 'm6 6 12 12 M18 6 6 18',
  check: 'm5 12 4 4L19 6',
  alert: 'm12 3 10 18H2z M12 9v5 M12 17h.01',
  clock: 'M12 8v5l3 2 M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  search: 'm21 21-5-5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12 M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  'eye-off':
    'm3 3 18 18 M10 5h2c6 0 10 7 10 7a23 23 0 0 1-3 4 M6 6a23 23 0 0 0-4 6s4 7 10 7c2 0 4-.8 5-2 M10 10a3 3 0 0 0 4 4',
  layers: 'm12 3 10 5-10 5L2 8z M2 12l10 5 10-5 M2 16l10 5 10-5',
  bolt: 'm13 2-9 12h7l-1 8 10-13h-8z',
} as const
export type IconName = keyof typeof paths
export default function Icon({
  name,
  size = 20,
  ...props
}: SVGProps<SVGSVGElement> & { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <path d={paths[name]} />
    </svg>
  )
}
