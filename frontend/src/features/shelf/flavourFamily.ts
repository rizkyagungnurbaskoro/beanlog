/** Flavour families; each has a `--flavour-*` token in styles/tokens.css. */
export type FlavourFamily =
  | 'floral' | 'citrus' | 'orchard' | 'berry' | 'dried' | 'sugar' | 'cocoa' | 'spice' | 'none'

const WORDS: Record<Exclude<FlavourFamily, 'none'>, string> = {
  floral: 'floral flower blossom jasmine rose lavender hibiscus elderflower chamomile bergamot-flower honeysuckle violet tea',
  citrus: 'citrus citric lemon lime orange mandarin tangerine grapefruit yuzu bergamot pomelo lemongrass kumquat',
  orchard: 'apple pear peach apricot nectarine plum mango pineapple papaya melon lychee passionfruit guava banana kiwi tropical stonefruit',
  berry: 'berry strawberry blueberry raspberry blackberry blackcurrant redcurrant currant cranberry mulberry cherry grape pomegranate',
  dried: 'dried raisin sultana date fig prune jammy wine winey rum',
  sugar: 'sugar caramel honey molasses toffee vanilla syrup maple panela nougat butterscotch sweet jaggery',
  cocoa: 'cocoa cacao chocolate nut nutty almond hazelnut walnut peanut pecan cashew malt praline',
  spice: 'spice spicy cinnamon clove cardamom nutmeg pepper ginger anise cedar tobacco leather smoke smoky wood woody herbal earthy',
}

const FAMILY_OF = new Map<string, FlavourFamily>(
  Object.entries(WORDS).flatMap(([family, words]) =>
    words.split(' ').map((word) => [word, family as FlavourFamily] as const),
  ),
)

function familyOfWord(word: string): FlavourFamily | undefined {
  const forms = [word, word.replace(/ies$/, 'y'), word.replace(/es$/, ''), word.replace(/s$/, '')]
  for (const form of forms) {
    const family = FAMILY_OF.get(form)
    if (family) return family
  }
  return undefined
}

/**
 * The family of a free-text tasting note. "Dried …" is always dried fruit;
 * otherwise the last known word decides, as in "orange blossom" (floral) or
 * "brown sugar" (sugar). Unknown and missing notes are `none`.
 */
export function flavourFamily(note: string | null | undefined): FlavourFamily {
  const words = (note ?? '')
    .toLowerCase()
    .replace(/\b(passion|stone)[\s-]+fruit/g, '$1fruit')
    .split(/[^a-z]+/)
    .filter(Boolean)
  if (words.includes('dried')) return 'dried'
  for (let i = words.length - 1; i >= 0; i--) {
    const family = familyOfWord(words[i])
    if (family) return family
  }
  return 'none'
}
