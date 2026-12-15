// Shared read-only catalog search for authenticated Pages admin and Vite dev.
// Providers are fixed here: the client cannot choose an upstream URL.
import { imageUrl, imdbId, musicBrainzReference } from '../src/utils/shelf.js'
import { CD_FORMATS } from '../src/utils/cds.js'

const USER_AGENT = 'LeoPersonalShelf/1.0 (https://leodeng.dev)'
const quote = text => text.replace(/[\\"]/g, '\\$&')
const artistCredit = value => (value['artist-credit'] || [])
  .map(credit => typeof credit === 'string' ? credit : `${credit.name || credit.artist?.name || ''}${credit.joinphrase || ''}`).join('')

function cdRelease(release) {
  const musicBrainzId = musicBrainzReference(release.id)?.id
  const artist = artistCredit(release)
  const formats = (release.media || []).map(medium => medium.format || '').filter(Boolean)
  if (!musicBrainzId || !release.title || !artist || !formats.some(format => CD_FORMATS.includes(format))) return null
  return {
    musicBrainzId,
    title: release.title,
    artist,
    date: release.date || '',
    country: release.country || '',
    barcode: release.barcode || '',
    disambiguation: release.disambiguation || '',
    formats,
    labels: [...new Set((release['label-info'] || [])
      .map(info => [info.label?.name, info['catalog-number']].filter(Boolean).join(' / ')).filter(Boolean))],
  }
}

export function createShelfCatalogSearch(fetcher = (...args) => globalThis.fetch(...args)) {
  const cache = new Map()
  let lastMusicBrainzSearch = 0
  const fail = (status, message) => Object.assign(new Error(message), { status })
  const year = value => String(value || '').match(/^\+?(\d{4})/)?.[1] || ''
  function endpoint(base, params) { const url = new URL(base); url.search = new URLSearchParams(params); return url.href }
  async function getJSON(url, { allowMissing = false } = {}) {
    const response = await fetcher(url, { headers: { 'User-Agent': USER_AGENT, Accept: 'application/json' }, signal: AbortSignal.timeout(15_000) })
    if (allowMissing && response.status === 404) return null
    if (!response.ok) throw fail([429, 503].includes(response.status) ? 429 : 502, 'The catalog is temporarily unavailable. Please try again shortly.')
    const data = await response.json()
    if (data.error) throw fail(502, 'The catalog could not complete this search. Try a shorter title.')
    return data
  }
  const values = (entity, property) => (entity.claims?.[property] || []).filter(claim => claim.rank !== 'deprecated').map(claim => claim.mainsnak?.datavalue?.value).filter(value => value !== undefined)

  async function movies(query) {
    const search = await getJSON(endpoint('https://www.wikidata.org/w/api.php', { action: 'wbsearchentities', search: query, language: 'en', type: 'item', format: 'json', limit: '20', maxlag: '5' }))
    const ids = (search.search || []).map(item => item.id).filter(id => /^Q\d+$/.test(id))
    if (!ids.length) return []
    const data = await getJSON(endpoint('https://www.wikidata.org/w/api.php', { action: 'wbgetentities', ids: ids.join('|'), props: 'claims|labels|descriptions|sitelinks', languages: 'en|zh|zh-hans', format: 'json', maxlag: '5' }))
    const results = ids.map(id => data.entities?.[id]).filter(Boolean).filter(entity => {
      const film = values(entity, 'P31').some(value => ['Q11424', 'Q202866', 'Q24869', 'Q506240'].includes(value.id)) || /\b(film|movie)\b/i.test(entity.descriptions?.en?.value || '')
      return film && values(entity, 'P345').some(value => imdbId(value))
    }).slice(0, 8).map(entity => ({
      catalogId: entity.id, type: 'movie', title: { en: entity.labels?.en?.value || query, zh: entity.labels?.['zh-hans']?.value || entity.labels?.zh?.value || '' },
      year: values(entity, 'P577').map(value => year(value.time)).filter(Boolean).sort()[0] || '',
      imdbId: values(entity, 'P345').map(imdbId).find(Boolean), posterUrl: '',
      description: entity.descriptions?.en?.value || '',
      wikipediaTitle: entity.sitelinks?.enwiki?.title || '',
    }))
    const titles = results.map(item => item.wikipediaTitle).filter(Boolean)
    if (titles.length) {
      // Missing artwork must not prevent adding an otherwise identified film.
      try {
        const images = await getJSON(endpoint('https://en.wikipedia.org/w/api.php', { action: 'query', titles: titles.join('|'), prop: 'pageimages', piprop: 'thumbnail', pithumbsize: '400', pilicense: 'any', format: 'json', formatversion: '2', maxlag: '5' }))
        const pages = new Map((images.query?.pages || []).map(page => [page.title, page]))
        for (const item of results) {
          item.posterUrl = imageUrl(pages.get(item.wikipediaTitle)?.thumbnail?.source)
          if (item.posterUrl) item.posterSourceUrl = `https://en.wikipedia.org/wiki/${encodeURIComponent(item.wikipediaTitle.replaceAll(' ', '_'))}`
        }
      } catch { /* Leave a title placeholder; the editor also supports R2 uploads. */ }
    }
    return results.map(({ wikipediaTitle, ...item }) => item)
  }
  async function shows(query) {
    const data = await getJSON(endpoint('https://api.tvmaze.com/search/shows', { q: query }))
    return data.slice(0, 8).map(({ show }) => ({
      catalogId: `tvmaze-${show.id}`, type: 'tv', title: { en: show.name, zh: '' }, year: year(show.premiered),
      imdbId: imdbId(show.externals?.imdb), posterUrl: imageUrl(show.image?.medium),
      description: [show.language, show.network?.name || show.webChannel?.name].filter(Boolean).join(' · '),
    }))
  }
  function checkMusicBrainzRate() {
    // MusicBrainz asks clients to stay at or below one metadata request/second.
    if (Date.now() - lastMusicBrainzSearch < 1100) throw fail(429, 'Please wait a moment before searching MusicBrainz again.')
    lastMusicBrainzSearch = Date.now()
  }
  async function albums(query, artist) {
    checkMusicBrainzRate()
    const expression = `releasegroup:"${quote(query)}" AND primarytype:album${artist ? ` AND artist:"${quote(artist)}"` : ''}`
    const data = await getJSON(endpoint('https://musicbrainz.org/ws/2/release-group/', { query: expression, fmt: 'json', limit: '8' }))
    return (data['release-groups'] || []).map(group => ({
      catalogId: group.id, type: 'album', title: { en: group.title, zh: '' }, year: year(group['first-release-date']),
      artist: artistCredit(group),
      musicBrainzId: group.id, musicBrainzKind: 'release-group', description: group.disambiguation || '',
    }))
  }
  async function cds(query, artist, catalogNumber, offset) {
    const reference = musicBrainzReference(query)
    if (reference?.kind === 'release-group' || (!reference && /^https?:\/\//i.test(query))) {
      throw fail(400, 'Paste a MusicBrainz release link or search by title, barcode or catalog number.')
    }
    checkMusicBrainzRate()
    const base = 'https://musicbrainz.org/ws/2/release/'
    if (reference) {
      const release = await getJSON(endpoint(base + reference.id, { fmt: 'json', inc: 'artist-credits+labels+media' }), { allowMissing: true })
      const item = release && cdRelease(release)
      return { items: item ? [item] : [], hasMore: false }
    }
    const barcode = query.replace(/[\s-]/g, '')
    const clauses = [
      query && (/^\d{8,14}$/.test(barcode) ? `barcode:"${barcode}"` : `release:"${quote(query)}"`),
      artist && `artist:"${quote(artist)}"`,
      catalogNumber && `catno:"${quote(catalogNumber)}"`,
      `(${CD_FORMATS.map(format => `format:"${format}"`).join(' OR ')})`,
    ]
    const data = await getJSON(endpoint(base, { query: clauses.filter(Boolean).join(' AND '), fmt: 'json', limit: '20', offset }))
    return {
      items: (data.releases || []).map(cdRelease).filter(Boolean),
      hasMore: offset + 20 < data.count && offset < 980,
    }
  }
  async function searchShelfCatalog(params) {
    const type = params.get('type')
    const query = (params.get('q') || '').trim()
    const artist = (params.get('artist') || '').trim()
    const catalogNumber = type === 'cd' ? (params.get('catalogNumber') || '').trim() : ''
    const offset = type === 'cd' ? Number(params.get('offset') || 0) : 0
    if (!['movie', 'tv', 'album', 'cd'].includes(type)) throw fail(400, 'Choose Movies, TV shows, Albums or CDs.')
    if (type === 'cd' && ((!query && !catalogNumber) || catalogNumber.length > 80 ||
        !Number.isInteger(offset) || offset < 0 || offset > 980 || offset % 20)) throw fail(400, 'Enter a title, barcode, MusicBrainz release link or catalog number.')
    if ((query.length < 2 && type !== 'cd') || query.length > 160 || artist.length > 160) throw fail(400, 'Search titles must have 2 to 160 characters.')
    const key = JSON.stringify([type, query.toLowerCase(), artist.toLowerCase(), catalogNumber.toLowerCase(), offset])
    const saved = cache.get(key)
    if (saved && saved.expires > Date.now()) return saved.data
    try {
      const results = type === 'cd' ? await cds(query, artist, catalogNumber, offset)
        : { items: await (type === 'movie' ? movies(query) : type === 'tv' ? shows(query) : albums(query, artist)) }
      const data = { ...results, provider: type === 'movie' ? 'Wikidata / Wikipedia' : type === 'tv' ? 'TVmaze' : 'MusicBrainz / Cover Art Archive' }
      if (cache.size >= 50) cache.delete(cache.keys().next().value)
      cache.set(key, { data, expires: Date.now() + 10 * 60_000 })
      return data
    } catch (error) {
      if (error.status) throw error
      throw fail(502, type === 'cd' ? 'MusicBrainz could not be reached. Try searching again.' : 'The catalog could not be reached. You can retry or fill in the fields manually.')
    }
  }

  return searchShelfCatalog
}

export const searchShelfCatalog = createShelfCatalogSearch()
