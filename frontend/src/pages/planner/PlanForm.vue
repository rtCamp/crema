<template>
  <div class="flex h-full flex-col">
    <LayoutHeader
      :crumbs="[
        {
          label: doc ? doc.title || doc.name : name,
          route: { name: 'plan', params: { name } },
        },
      ]"
    >
      <template #right-header>
        <Badge size="lg" theme="blue" :label="__('Read-only record')" />
      </template>
    </LayoutHeader>
    <LoadState
      :loading="plan.loading.value && !doc"
      :error="doc ? null : plan.error.value"
      @retry="plan.load()"
    >
      <RecordLayout v-if="doc" v-model="q.tab" :tabs="tabs">
        <template #tab="{ tab: current }">
          <div
            v-if="current === 'overview'"
            class="flex flex-col gap-4 p-3 sm:p-5"
          >
            <div class="grid grid-cols-2 gap-3 lg:grid-cols-3">
              <KpiTile
                :label="__('Requirements')"
                :value="requirements.length"
                :note="__('from the client')"
              />
              <KpiTile
                :label="__('Steps')"
                :value="counts.total"
                :note="__('{0} sections', [sectionRows.length])"
              />
              <KpiTile
                :label="__('Applied')"
                :value="counts.applied"
                tone="green"
                :note="__('of {0} steps', [counts.total])"
              />
              <KpiTile
                :label="__('Proposed')"
                :value="counts.proposed"
                :note="__('awaiting a decision')"
              />
              <KpiTile
                :label="__('Failed')"
                :value="counts.failed"
                :tone="counts.failed ? 'red' : ''"
                :note="__('or partly applied')"
              />
              <KpiTile
                :label="__('Manual or development')"
                :value="counts.manual"
                :tone="counts.manual ? 'amber' : ''"
                :note="__('never applied by the AI')"
              />
            </div>
            <p
              v-if="doc.summary"
              class="whitespace-pre-wrap text-p-base text-ink-gray-7"
            >
              {{ doc.summary }}
            </p>
          </div>

          <ListViewBuilder
            v-else-if="current === 'requirements'"
            class="pt-3"
            row-key="requirement_id"
            :columns="requirementColumns"
            :rows="requirements"
            :row-height="56"
            :show-footer="false"
            :empty-state="{
              icon: 'lucide-file-text',
              title: __('No requirements recorded'),
              description: '',
            }"
          >
            <template #cell="{ column, row, item }">
              <span
                v-if="column.key === 'requirement'"
                class="flex min-w-0 flex-col"
              >
                <span class="truncate text-base text-ink-gray-8">{{
                  item
                }}</span>
                <span
                  v-if="row.quote"
                  class="truncate text-p-xs italic text-ink-gray-5"
                  >“{{ row.quote }}”</span
                >
              </span>
              <span
                v-else
                class="truncate text-base text-ink-gray-6"
                :class="column.key === 'requirement_id' ? 'font-mono' : ''"
              >
                {{ display(item) }}
              </span>
            </template>
          </ListViewBuilder>

          <ListViewBuilder
            v-else-if="current === 'sections'"
            class="pt-3"
            row-key="key"
            :columns="sectionColumns"
            :rows="sectionRows"
            :show-footer="false"
            :on-row-click="(row) => openSection(row.section)"
            :empty-state="{
              icon: 'lucide-layers',
              title: __('No sections'),
              description: '',
            }"
          >
            <template #cell="{ column, item }">
              <span
                class="truncate text-base"
                :class="
                  column.key === 'section'
                    ? 'text-ink-gray-8'
                    : 'text-ink-gray-6'
                "
              >
                {{
                  column.key === "section"
                    ? item || __("No section")
                    : display(item)
                }}
              </span>
            </template>
          </ListViewBuilder>

          <PlanSteps
            v-else
            :plan="name"
            :sections="sectionRows.map((row) => row.section).filter(Boolean)"
          />
        </template>

        <template #side>
          <div class="space-y-1.5 p-4">
            <div class="text-lg font-medium text-ink-gray-9">
              {{ doc.title || doc.name }}
            </div>
            <div class="text-p-sm text-ink-gray-6">
              {{ [doc.client, doc.domain].filter(Boolean).join(" · ") }}
            </div>
          </div>
          <Section :label="__('Plan')">
            <Field :label="__('Client')" :value="doc.client" />
            <Field :label="__('Domain')" :value="doc.domain" />
            <Field :label="__('Summary')">
              <span class="whitespace-pre-wrap text-p-sm">{{
                doc.summary || "—"
              }}</span>
            </Field>
          </Section>
          <Section :label="__('Progress')">
            <Field :label="__('Steps')" :value="counts.total" />
            <Field :label="__('Applied')" :value="counts.applied" />
            <Field :label="__('Proposed')" :value="counts.proposed" />
            <Field :label="__('Failed')" :value="counts.failed" />
          </Section>
          <Section :label="__('Record')" :open="false">
            <Field
              :label="__('Created')"
              :value="formatDateTime(doc.creation)"
            />
            <Field
              :label="__('Updated')"
              :value="formatDateTime(doc.modified)"
            />
            <Field :label="__('ID')" :value="doc.name" mono />
          </Section>
        </template>
      </RecordLayout>
    </LoadState>
  </div>
</template>

<script setup>
import { computed, watch } from "vue";
import { useRoute } from "vue-router";
import { Badge } from "frappe-ui";
import { __ } from "../../boot";
import { getDocWithPermissions, getList } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import { useQueryState } from "../../composables/useQueryState";
import { display, formatDateTime } from "../../utils";
import Field from "../../components/Field.vue";
import KpiTile from "../../components/KpiTile.vue";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import LoadState from "../../components/LoadState.vue";
import RecordLayout from "../../components/RecordLayout.vue";
import Section from "../../components/Section.vue";
import PlanSteps from "./PlanSteps.vue";

const route = useRoute();
const name = computed(() => route.params.name);
const { state: q } = useQueryState({ tab: "overview", filters: "" });

const tabs = [
  { label: __("Overview"), value: "overview", icon: "lucide-layout-dashboard" },
  {
    label: __("Requirements"),
    value: "requirements",
    icon: "lucide-file-text",
  },
  { label: __("Sections"), value: "sections", icon: "lucide-layers" },
  { label: __("Steps"), value: "steps", icon: "lucide-list-checks" },
];
const requirementColumns = [
  { label: __("ID"), key: "requirement_id", width: "6rem", mobile: true },
  {
    label: __("Requirement"),
    key: "requirement",
    width: "34rem",
    mobile: true,
  },
  { label: __("Page"), key: "page", width: "5rem" },
];
const sectionColumns = [
  { label: __("Section"), key: "section", width: "14rem", mobile: true },
  { label: __("Description"), key: "description", width: "26rem" },
  { label: __("Applied"), key: "applied", width: "6rem", align: "right" },
  {
    label: __("Steps"),
    key: "count",
    width: "6rem",
    align: "right",
    mobile: true,
  },
];

const plan = useLoader(
  () => getDocWithPermissions("Crema Setup Plan", name.value),
  { immediate: false },
);
// Every step's status, kind and section, for the counts; the Steps tab pages through the steps themselves.
const stepStats = useLoader(
  () =>
    getList("Crema Setup Step", {
      fields: ["section", "status", "kind"],
      filters: [["plan", "=", name.value]],
    }),
  { immediate: false, initial: [] },
);
watch(
  name,
  () => {
    plan.load();
    stepStats.load();
  },
  { immediate: true },
);

const doc = computed(() =>
  plan.data.value?.doc?.name === name.value ? plan.data.value.doc : null,
);
const requirements = computed(() => doc.value?.requirements || []);
const steps = computed(() => stepStats.data.value || []);

const counts = computed(() => ({
  total: steps.value.length,
  applied: steps.value.filter((row) => row.status === "Applied").length,
  proposed: steps.value.filter((row) => row.status === "Proposed").length,
  failed: steps.value.filter((row) =>
    ["Failed", "Partly applied"].includes(row.status),
  ).length,
  manual: steps.value.filter((row) => row.kind && row.kind !== "Change").length,
}));

const sectionRows = computed(() => {
  const rows = (doc.value?.sections || []).map((row) => ({
    section: row.section,
    description: row.description,
  }));
  for (const step of steps.value) {
    if (!rows.some((row) => row.section === step.section)) {
      rows.push({ section: step.section, description: "" });
    }
  }
  return rows.map((row, index) => {
    const inSection = steps.value.filter(
      (step) => step.section === row.section,
    );
    return {
      ...row,
      key: `${index}-${row.section}`,
      count: inSection.length,
      applied: inSection.filter((step) => step.status === "Applied").length,
    };
  });
});

function openSection(section) {
  q.filters = section ? JSON.stringify([["section", "=", section]]) : "";
  q.tab = "steps";
}
</script>
