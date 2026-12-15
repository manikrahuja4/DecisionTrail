import './brand.css';

/** Display the approved artwork, framing out its transparent export margins. */
export function BrandLogo({ light = false }: { light?: boolean }) {
  return <svg className={`brand-logo${light ? ' brand-logo--light' : ''}`} viewBox="147 180 1867 355" role="img" aria-label="DecisionTrail">
    <title>DecisionTrail</title>
    <image href="/brand/decisiontrail-logo.png" width="2172" height="724" />
  </svg>;
}

export function BrandMark() {
  return <img className="brand-symbol" src="/favicon.svg?v=decisiontrail-d1" alt="DecisionTrail" width="48" height="48" />;
}
