import { useEffect } from 'react'
import { LandingFooter, LandingNav, jumpTo } from './LandingChrome'
import { About, Capabilities, FinalCta, Hero, HowItWorks, Problem, ProductPreview } from './Sections'

export default function Landing() {
  useEffect(() => {
    const prev = document.title
    document.title = 'LedgerTwin — Every Loan Has Two Sides. Make Sure They Agree.'
    return () => {
      document.title = prev
    }
  }, [])
  // Deep links such as /#capabilities.
  useEffect(() => {
    const id = window.location.hash.slice(1)
    if (id) window.setTimeout(() => jumpTo(id), 50)
  }, [])

  return (
    <div className="lp min-h-dvh">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-lp-btn focus:px-4 focus:py-2 focus:text-lp-btn-fg">Skip to content</a>
      <LandingNav />
      <main id="main" tabIndex={-1} className="outline-none">
        <Hero />
        <Problem />
        <HowItWorks />
        <Capabilities />
        <About />
        <ProductPreview />
        <FinalCta />
      </main>
      <LandingFooter />
    </div>
  )
}
