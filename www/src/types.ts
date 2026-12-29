import type { Feature, Geometry, Polygon, MultiPolygon } from 'geojson'

export type ParcelProperties = {
  block?: string
  lot?: string
  qual?: string
  addr?: string
  owner?: string
  streets?: string
  year?: number
  paid?: number
  billed?: number
  area_sqft?: number
  unit_sqft?: number
  paid_per_sqft?: number
  billed_per_sqft?: number
  billed_per_capita?: number
  geoid?: string
  ward?: string
  ward_split?: Record<string, number>  // area fraction per ward, for features crossing a ward line
  hood?: string       // neighborhood (JC Open Data `jersey-city-neighborhoods`)
  council_person?: string
  population?: number
  paid_per_capita?: number
  stories?: number
  units?: number
  proposed_units?: number  // a proposed (unbuilt) building's units, per MOD-IV
  yr_built?: number
  av?: number         // taxable net assessed value, latest MOD-IV (lot / unit views)
  av_x?: number       // exempt / PILOT (class 15*) net assessed value
  tax_lots?: string[] // latest tax-list lots this map lot carries, where the map's outlines lag a split / renumbering
  off_list?: boolean   // latest-year map lot with no tax-list lot
  statute?: string     // statute of the lot's largest record carrying one, e.g. 40A:20-1 (PILOT), 54:4-3.6 (charity)
  pilot_end?: string   // latest in-lieu (PILOT) payment end date, YYYY-MM-DD
  billed_full?: boolean // a PILOT (exempt value, or in-lieu payments running past the year) billed at the full rate
  bill_ratio?: number // latest year's bill ÷ (av × tax rate), where off by >5% (0: taxable, no bill under this lot number)
  bldg_sqft?: number
  bldg_desc?: string
  lots?: Geometry      // tax-lot fragments geometry (ward geometry toggle)
  blocks?: Geometry    // tax-block outlines geometry (ward geometry toggle)
  boundary?: Geometry  // original ward boundary geometry (ward geometry toggle)
}

export type ParcelFeature = Feature<Polygon | MultiPolygon, ParcelProperties>

// What deck.gl hands accessors for a `GeoJsonLayer<ParcelProperties>`: same
// properties, un-narrowed geometry. Accessors that only read `properties`
// should take this so they're usable from both layer types.
export type ParcelFeatureLike = Feature<Geometry, ParcelProperties>
