<template>
  <div class="flex w-full flex-col gap-6 px-3 pb-10 pt-4 sm:px-5">
    <LayoutHeader>
      <template #right-header>
        <TabButtons
          :model-value="q.days"
          :buttons="dayOptions"
          @update:model-value="(value) => (q.days = value)"
        />
        <Reload :loading="stats.loading.value" @click="refresh" />
      </template>
    </LayoutHeader>
    <LoadState
      :loading="stats.loading.value && !stats.data.value"
      :error="stats.data.value ? null : stats.error.value"
      @retry="stats.load()"
    >
      <template v-if="data">
        <div class="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3">
          <KpiTile
            :label="__('Calls today')"
            :value="kpis.calls_today"
            :note="callsNote"
          />
          <KpiTile
            :label="__('Writes today')"
            :value="kpis.writes_today"
            :note="previewsNote"
          />
          <KpiTile
            :label="__('Denied today')"
            :value="kpis.denied_today"
            :tone="kpis.denied_today ? 'amber' : ''"
            :note="__('refused by a gate')"
          />
          <KpiTile
            :label="__('Errors today')"
            :value="kpis.errors_today"
            :tone="kpis.errors_today ? 'red' : ''"
            :note="__('failed calls')"
          />
          <KpiTile
            :label="__('Active users today')"
            :value="kpis.active_users"
            :note="usersNote"
          />
          <KpiTile
            :label="__('Connections')"
            :value="kpis.connections"
            :note="clientsNote"
          />
        </div>

        <div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <PageSection :title="__('Calls per day')" boxed>
            <template #actions>
              <div class="flex gap-3 text-xs text-ink-gray-6">
                <span class="inline-flex items-center gap-1.5">
                  <span
                    class="size-2.5 rounded-sm bg-surface-blue-3"
                    aria-hidden="true"
                  />{{ __("Reads") }}
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span
                    class="size-2.5 rounded-sm bg-surface-blue-7"
                    aria-hidden="true"
                  />{{ __("Writes") }}
                </span>
              </div>
            </template>
            <EmptyState
              v-if="!hasCalls"
              icon="lucide-activity"
              :title="__('No calls yet')"
              :description="
                __('Calls appear here once someone connects an AI client.')
              "
            />
            <div v-else class="flex flex-col gap-2">
              <div
                class="flex h-44 items-end border-b border-outline-gray-1 pt-2"
                :class="data.daily.length > 14 ? 'gap-1' : 'gap-2 sm:gap-3'"
                role="img"
                :aria-label="__('Calls per day')"
              >
                <Tooltip
                  v-for="day in data.daily"
                  :key="day.date"
                  :text="dayTooltip(day)"
                  :hover-delay="100"
                >
                  <div
                    class="flex h-full min-w-0 flex-1 flex-col justify-end gap-px"
                    tabindex="0"
                  >
                    <div
                      class="rounded-t-sm bg-surface-blue-3"
                      :style="{ height: barHeight(day.reads) }"
                      :class="day.writes ? '' : 'rounded-b-none'"
                    />
                    <div
                      class="bg-surface-blue-7"
                      :style="{ height: barHeight(day.writes) }"
                    />
                  </div>
                </Tooltip>
              </div>
              <div
                class="flex"
                :class="data.daily.length > 14 ? 'gap-1' : 'gap-2 sm:gap-3'"
              >
                <span
                  v-for="(day, index) in data.daily"
                  :key="day.date"
                  class="min-w-0 flex-1 truncate text-center text-xs text-ink-gray-5"
                >
                  {{ dayLabel(day.date, index) }}
                </span>
              </div>
            </div>
          </PageSection>

          <PageSection :title="__('Top tools, {0} days', [days])" boxed>
            <EmptyState
              v-if="!data.top_tools.length"
              icon="lucide-wrench"
              :title="__('No tool calls in this period')"
            />
            <div v-else class="flex flex-col gap-3">
              <div
                v-for="row in data.top_tools"
                :key="row.tool"
                class="flex items-center gap-2.5 text-sm"
              >
                <span
                  class="w-36 shrink-0 truncate font-mono text-xs text-ink-gray-7 sm:w-44"
                  :title="row.tool"
                >
                  {{ row.tool }}
                </span>
                <span
                  class="h-2 flex-1 overflow-hidden rounded-full bg-surface-gray-2"
                >
                  <span
                    class="block h-2 rounded-full bg-surface-blue-7"
                    :style="{ width: share(row.calls, topMax) }"
                  />
                </span>
                <span
                  class="w-12 shrink-0 text-right tabular-nums text-ink-gray-7"
                  >{{ display(row.calls) }}</span
                >
              </div>
            </div>

            <div
              class="mt-2 flex flex-col gap-3 border-t border-outline-gray-1 pt-4"
            >
              <h3 class="text-sm font-semibold text-ink-gray-8">
                {{ __("Denials by gate") }}
              </h3>
              <p
                v-if="!data.denials_by_gate.length"
                class="text-p-sm text-ink-gray-5"
              >
                {{ __("Nothing was denied in this period.") }}
              </p>
              <div
                v-for="row in data.denials_by_gate"
                :key="row.gate"
                class="flex items-center gap-2.5 text-sm"
              >
                <span class="w-36 shrink-0 truncate text-ink-gray-7 sm:w-44">{{
                  row.gate || __("Other")
                }}</span>
                <span
                  class="h-2 flex-1 overflow-hidden rounded-full bg-surface-gray-2"
                >
                  <span
                    class="block h-2 rounded-full bg-surface-amber-7"
                    :style="{ width: share(row.count, gateMax) }"
                  />
                </span>
                <span
                  class="w-12 shrink-0 text-right tabular-nums text-ink-gray-7"
                  >{{ display(row.count) }}</span
                >
              </div>
            </div>
          </PageSection>
        </div>

        <div class="flex flex-col">
          <div class="flex items-center justify-between gap-2 pb-2">
            <h2 class="text-lg font-medium text-ink-gray-9">
              {{ __("Recent denials") }}
            </h2>
            <Button
              v-if="can('activity')"
              variant="ghost"
              :label="__('View all activity')"
              :route="{ name: 'activity' }"
            />
          </div>
          <ListViewBuilder
            class="-mx-3 sm:-mx-5"
            :columns="denialColumns"
            :rows="data.recent_denials"
            :show-footer="false"
            :row-route="
              can('activity')
                ? (row) => ({
                    name: 'activity-entry',
                    params: { name: row.name },
                  })
                : null
            "
            :empty-state="{
              icon: 'lucide-shield-alert',
              title: __('No denials'),
              description: __('Calls refused by a gate show up here.'),
            }"
          >
            <template #cell="{ column, row, item }">
              <span
                v-if="column.key === 'tool'"
                class="truncate font-mono text-sm text-ink-gray-8"
                >{{ display(item) }}</span
              >
              <Badge
                v-else-if="column.key === 'gate'"
                theme="amber"
                :label="item || __('Other')"
              />
              <span
                v-else-if="column.key === 'creation'"
                class="truncate text-p-xs text-ink-gray-6"
                >{{ formatDateTime(item) }}</span
              >
              <span
                v-else-if="column.key === 'record'"
                class="truncate text-base text-ink-gray-6"
                >{{ recordLabel(row) }}</span
              >
              <span v-else class="truncate text-base text-ink-gray-6">{{
                display(item)
              }}</span>
            </template>
          </ListViewBuilder>
        </div>
      </template>
    </LoadState>
  </div>
</template>

<script setup>
import { computed, watch } from "vue";
import { Badge, Button, TabButtons, Tooltip, dayjs } from "frappe-ui";
import { getOverviewStats } from "../../api/overview";
import { toastError } from "../../api/client";
import { useQueryState } from "../../composables/useQueryState";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import Reload from "../../components/view-controls/Reload.vue";
import { useLoader } from "../../composables/useLoader";
import { __, can } from "../../boot";
import { display, formatDateTime } from "../../utils";
import EmptyState from "../../components/EmptyState.vue";
import KpiTile from "../../components/KpiTile.vue";
import LoadState from "../../components/LoadState.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import PageSection from "./OverviewCard.vue";

const denialColumns = [
  { label: __("Tool"), key: "tool", width: "14rem", mobile: true },
  { label: __("User"), key: "user", width: "14rem" },
  { label: __("Record"), key: "record", width: "minmax(10rem, 1fr)" },
  { label: __("Blocked at"), key: "gate", width: "10rem", mobile: true },
  { label: __("When"), key: "creation", width: "9rem" },
];

const { state: q } = useQueryState({ days: 7 });
const days = computed(() => q.days);
const dayOptions = [
  { label: __("7 days"), value: 7 },
  { label: __("14 days"), value: 14 },
  { label: __("30 days"), value: 30 },
];

const stats = useLoader(() => getOverviewStats(days.value));

watch(days, () => stats.load());

/** Load the figures again. The page keeps showing the ones it has, so a failure is said in a toast. */
async function refresh() {
  await stats.load();
  if (stats.error.value) {
    toastError(stats.error.value, __("Could not refresh the overview"));
  }
}

const data = computed(() => {
  const value = stats.data.value;
  if (!value) {
    return null;
  }
  return {
    kpis: value.kpis || {},
    daily: value.daily || [],
    top_tools: value.top_tools || [],
    denials_by_gate: value.denials_by_gate || [],
    recent_denials: value.recent_denials || [],
  };
});
const kpis = computed(() => data.value?.kpis || {});

const callsNote = computed(() => {
  const today = kpis.value.calls_today;
  const lastWeek = kpis.value.calls_same_day_last_week;
  if (
    today === null ||
    today === undefined ||
    lastWeek === null ||
    lastWeek === undefined
  ) {
    return "";
  }
  if (!lastWeek) {
    return __("{0} on the same day last week", [lastWeek]);
  }
  const change = Math.round(((today - lastWeek) / lastWeek) * 100);
  return change >= 0
    ? __("+{0}% on the same day last week", [change])
    : __("{0}% on the same day last week", [change]);
});
const previewsNote = computed(() =>
  __("{0} previews", [display(kpis.value.previews_today)]),
);
const usersNote = computed(() =>
  __("of {0} users with access", [display(kpis.value.users_with_access)]),
);
const clientsNote = computed(() =>
  __("{0} clients, active tokens", [display(kpis.value.clients)]),
);

const chartMax = computed(() =>
  Math.max(
    1,
    ...(data.value?.daily || []).map(
      (day) => (day.reads || 0) + (day.writes || 0),
    ),
  ),
);
const hasCalls = computed(() =>
  (data.value?.daily || []).some((day) => day.reads || day.writes),
);
const topMax = computed(() =>
  Math.max(1, ...(data.value?.top_tools || []).map((row) => row.calls || 0)),
);
const gateMax = computed(() =>
  Math.max(
    1,
    ...(data.value?.denials_by_gate || []).map((row) => row.count || 0),
  ),
);

function barHeight(count) {
  return `${((count || 0) / chartMax.value) * 100}%`;
}

function share(count, max) {
  return `${Math.max(2, ((count || 0) / max) * 100)}%`;
}

function dayLabel(date, index) {
  const total = data.value.daily.length;
  const day = dayjs(date);
  if (total <= 7) {
    return day.format("ddd");
  }
  const step = total > 14 ? 5 : 2;
  const fromEnd = total - 1 - index;
  return fromEnd % step === 0 ? day.format("D MMM") : "";
}

function dayTooltip(day) {
  return __("{0}: {1} reads, {2} writes, {3} denied, {4} errors", [
    dayjs(day.date).format("ddd D MMM"),
    day.reads || 0,
    day.writes || 0,
    day.denied || 0,
    day.errors || 0,
  ]);
}

function recordLabel(row) {
  if (row.ref_doctype && row.ref_name) {
    return `${row.ref_doctype} ${row.ref_name}`;
  }
  return row.ref_doctype || "—";
}
</script>
