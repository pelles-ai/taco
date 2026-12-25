/** What the pages call each agent on the job, and how they write money. */
export const NAMES = {
  contractor: 'General contractor',
  mechanical: 'Mechanical',
  electrical: 'Electrical',
  structural: 'Structural',
  'fire-protection': 'Fire protection',
  architectural: 'Architectural',
  plumbing: 'Plumbing',
  'air-unit-supplier': 'Air unit supplier',
  'switchgear-supplier': 'Switchgear supplier',
};

export const money = (n) => `$${Math.round(n).toLocaleString('en-US')}`;
