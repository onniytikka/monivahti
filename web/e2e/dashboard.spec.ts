import { expect, test, type Page } from '@playwright/test'

// The fake internet (e2e/server.py) serves three hourly prices at this URL:
// 08:00 2.5 · 09:00 7.1 · 10:00 1.9. The seeded watch "cheap-hours" (price < 3) already has
// an event for 08:00.
const watch = (name: string, extra = '', below = 3) => `name = "${name}"
source = { type = "http_json", url = "https://example.test/prices" }
extract = { type = "fields", each = "data", fields = { hour = "hour", price = "price"${extra} } }
condition = { type = "compare", field = "price", op = "<", value = ${below} }
`

const editor = (page: Page) => page.getByLabel('Watch (TOML)')
const stage = (page: Page, name: string) => page.getByRole('region', { name })

test('the watch list shows each watch with its last run and events', async ({ page }) => {
  await page.goto('/')
  const row = page.getByRole('row', { name: /cheap-hours/ })
  await expect(row).toContainText('unchanged')
  await expect(row.getByRole('cell').last()).toHaveText('1')
  await expect(page.getByLabel('Location')).toContainText('📍 Marbella, ES · shared')
})

test('write a watch, try it, save it', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'New watch' }).click()
  await editor(page).fill(watch('under-two', '', 2))
  await page.getByRole('button', { name: 'Try it' }).click()

  await expect(stage(page, 'Source')).toContainText('"hour": "09:00"')
  await expect(stage(page, 'Extract')).toContainText('3 records')
  const condition = stage(page, 'Condition')
  await expect(condition).toContainText('1 of 3 match · a run now would act on 1')
  await expect(condition.getByRole('listitem').filter({ hasText: '10:00' })).toContainText('new')

  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page).toHaveURL(/#\/watch\/under-two$/)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('under-two')
  await expect(page.getByText('Not run yet')).toBeVisible()

  await page.getByRole('link', { name: 'Watches' }).click()
  await expect(page.getByRole('row', { name: /under-two/ })).toContainText('never')
})

test('try marks records that are already events', async ({ page }) => {
  await page.goto('/#/watch/cheap-hours')
  await page.getByRole('button', { name: 'Try it' }).click()
  const condition = stage(page, 'Condition')
  await expect(condition).toContainText('2 of 3 match · a run now would act on 1 (1 already seen)')
  await expect(condition.getByRole('listitem').filter({ hasText: '08:00' })).toContainText(
    'already an event',
  )
})

test('a broken watch shows the stage where it stopped', async ({ page }) => {
  await page.goto('/#/new')
  await editor(page).fill(watch('broken').replace('price = "price"', 'price = "cost"'))
  await editor(page).press('Control+Enter') // the keyboard shortcut for Try it
  await expect(stage(page, 'Source')).toContainText('"price": 2.5') // fetched fine
  await expect(stage(page, 'Extract').getByRole('alert')).toContainText("no key 'cost'")
  await expect(stage(page, 'Condition')).toContainText('not reached')

  await editor(page).fill(watch('broken').replace('example.test/prices', 'example.test/nope'))
  await page.getByRole('button', { name: 'Try it' }).click()
  await expect(stage(page, 'Source').getByRole('alert')).toContainText('HTTP 404')
})

test('invalid TOML and taken names are explained, not saved', async ({ page }) => {
  await page.goto('/#/new')
  await editor(page).fill('name = "oops')
  await page.getByRole('button', { name: 'Try it' }).click()
  await expect(page.getByRole('alert')).toContainText('not valid TOML')

  await editor(page).fill(watch('cheap-hours'))
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('alert')).toContainText("a watch named 'cheap-hours' already exists")
  await expect(page).toHaveURL(/#\/new$/)
})

test('rename and delete a saved watch', async ({ page }) => {
  await page.goto('/#/new')
  await editor(page).fill(watch('to-rename'))
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page).toHaveURL(/#\/watch\/to-rename$/)

  await editor(page).fill(watch('renamed'))
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page).toHaveURL(/#\/watch\/renamed$/)

  await page.getByRole('button', { name: 'Delete…' }).click()
  await page.getByRole('button', { name: 'Delete renamed' }).click()
  await expect(page).toHaveURL(/#\/$/)
  await expect(page.getByRole('row', { name: /cheap-hours/ })).toBeVisible()
  await expect(page.getByRole('link', { name: /renamed|to-rename/ })).toHaveCount(0)
})

test('the events page lists events with their watch', async ({ page }) => {
  await page.goto('/#/events')
  const event = page.getByRole('listitem').filter({ hasText: '08:00' })
  await expect(event).toContainText('price 2.5 < 3')
  await event.getByRole('link', { name: 'cheap-hours' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('cheap-hours')
})
