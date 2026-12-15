import { musicBrainzReference } from './shelf.js'

export const CDS_PATH = 'src/content/cds.json'
export const CD_FORMATS = [
  'CD', '8cm CD', 'CD-R', '8cm CD-R', 'Enhanced CD', 'Copy Control CD',
  'DTS CD', 'HDCD', 'Data CD', 'Mixed Mode CD', 'Blu-spec CD', 'Blu-spec CD2',
  'SHM-CD', 'HQCD', 'UHQCD', 'Minimax CD', 'VinylDisc (CD side)', 'DualDisc (CD side)',
  'SACD', 'SHM-SACD', 'Hybrid SACD (CD layer)',
]

export function cdReleaseUrl(item) {
  return `https://musicbrainz.org/release/${item.musicBrainzId}`
}

export function cdArtworkItem(item) {
  return { type: 'album', musicBrainzId: item.musicBrainzId, musicBrainzKind: 'release' }
}

export function cdEdition(item) {
  return [item.formats.join(' + '), [item.country, item.date].filter(Boolean).join(' '),
    ...item.labels, item.barcode, item.disambiguation].filter(Boolean).join(' · ')
}

export function validateCdCollection(data) {
  if (!Array.isArray(data?.items) || Object.keys(data).length !== 1) return 'Invalid CD collection.'
  const ids = new Set()
  const textFields = ['title', 'artist', 'date', 'country', 'barcode', 'disambiguation']
  const fields = ['musicBrainzId', ...textFields, 'formats', 'labels']
  for (const item of data.items) {
    if (!item || Object.keys(item).length !== fields.length || !fields.every(field => Object.hasOwn(item, field))) return 'Invalid CD release fields.'
    const id = musicBrainzReference(item.musicBrainzId)?.id
    if (!id || item.musicBrainzId !== id || ids.has(id)) return 'CD releases must have unique MusicBrainz release IDs.'
    ids.add(id)
    if (!Array.isArray(item.formats) || !item.formats.some(format => CD_FORMATS.includes(format)) ||
        !item.formats.every(format => typeof format === 'string' && format.trim()) ||
        !Array.isArray(item.labels) || !item.labels.every(label => typeof label === 'string' && label.trim())) return 'Invalid CD release format or labels.'
    if (!textFields.every(field => typeof item[field] === 'string') ||
        !item.title.trim() || !item.artist.trim()) return 'A CD release needs a title and an artist.'
  }
  return ''
}
