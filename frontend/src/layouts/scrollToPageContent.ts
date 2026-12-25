/** Scroll only the content area. Moving the outer frame would hide the tab header. */
export function scrollToPageContent(target: Element | null) {
  const main = target?.closest('main')
  if (!main || !target) return

  const offset = target.getBoundingClientRect().top - main.getBoundingClientRect().top
  main.scrollTop += offset - 12
}
