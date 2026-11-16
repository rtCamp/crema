<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <LayoutHeader
      :crumbs="[
        {
          label: planTitle,
          route: {
            name: 'plan',
            params: { name: planName },
            query: { tab: 'steps' },
          },
        },
        {
          label: step ? step.step_id || step.name : stepName,
          route: {
            name: 'plan-step',
            params: { name: planName, step: stepName },
          },
        },
      ]"
    >
      <template #right-header>
        <Badge
          v-if="step"
          size="lg"
          :theme="statusTheme(step.status)"
          :label="statusLabel(step.status)"
        />
      </template>
    </LayoutHeader>
    <LoadState
      :loading="loader.loading.value && !step"
      :error="step ? null : loader.error.value"
      @retry="loader.load()"
    >
      <RecordLayout
        v-if="step"
        v-model="tab"
        :tabs="tabs"
        :record-id="step.step_id || step.name"
        mono-id
      >
        <template #tab="{ tab: current }">
          <div class="flex flex-col gap-4 px-3 py-4 sm:px-8 sm:py-6">
            <div
              v-if="step.error && current === 'changes'"
              class="flex items-start gap-2 rounded-lg bg-surface-red-2 px-3.5 py-2.5 text-p-sm text-ink-red-7"
              role="alert"
            >
              <span
                class="lucide-circle-x mt-0.5 size-4 shrink-0"
                aria-hidden="true"
              />
              <span class="whitespace-pre-wrap">{{ step.error }}</span>
            </div>

            <template v-if="current === 'changes'">
              <EmptyState
                v-if="!changes.length"
                class="py-16"
                icon="lucide-git-compare"
                :title="__('No changes')"
                :description="__('This step is done by hand.')"
              />
              <div
                v-for="(item, index) in changes"
                :key="item.name || index"
                class="flex flex-col gap-2 border-b pb-4"
              >
                <div class="flex flex-wrap items-center gap-1.5">
                  <span class="text-p-xs text-ink-gray-5"
                    >{{ index + 1 }}.</span
                  >
                  <span
                    class="font-mono text-base font-medium text-ink-gray-8"
                    >{{ item.tool }}</span
                  >
                  <Badge
                    :theme="statusTheme(item.status)"
                    :label="statusLabel(item.status)"
                  />
                  <Badge
                    v-if="item.site_state"
                    variant="outline"
                    :label="siteStateLabel(item.site_state)"
                  />
                  <Badge
                    v-if="item.edited"
                    theme="orange"
                    variant="outline"
                    :label="__('Edited')"
                  />
                  <span
                    v-if="item.requirement_id"
                    class="text-p-xs text-ink-gray-5"
                    >{{ item.requirement_id }}</span
                  >
                </div>
                <CodeBlock
                  v-if="item.arguments"
                  :text="prettyJson(item.arguments)"
                />
                <div
                  class="flex flex-wrap gap-x-4 gap-y-1 text-p-xs text-ink-gray-6"
                >
                  <span v-if="item.result_name">{{
                    __("Result: {0}", [item.result_name])
                  }}</span>
                  <span v-if="item.change_id" class="font-mono">{{
                    __("Change {0}", [item.change_id])
                  }}</span>
                </div>
                <span
                  v-if="item.error"
                  class="whitespace-pre-wrap text-p-xs text-ink-red-6"
                  >{{ item.error }}</span
                >
              </div>
            </template>

            <template v-else-if="current === 'source'">
              <EmptyState
                v-if="!quotes.length"
                class="py-16"
                icon="lucide-file-text"
                :title="__('No requirement is linked to this step')"
              />
              <div
                v-for="req in quotes"
                :key="req.requirement_id"
                class="flex flex-col gap-1.5"
              >
                <span class="text-p-xs text-ink-gray-5">
                  {{ req.requirement_id
                  }}<template v-if="req.page">
                    · {{ __("page {0}", [req.page]) }}</template
                  >
                </span>
                <p v-if="req.requirement" class="text-p-base text-ink-gray-8">
                  {{ req.requirement }}
                </p>
                <blockquote
                  v-if="req.quote"
                  class="whitespace-pre-wrap rounded border-s-2 border-outline-gray-3 bg-surface-gray-1 px-3 py-2 text-p-sm italic text-ink-gray-7"
                >
                  {{ req.quote }}
                </blockquote>
              </div>
            </template>

            <template v-else>
              <CodeBlock v-if="step.instructions" :text="step.instructions" />
              <EmptyState
                v-else
                class="py-16"
                icon="lucide-notebook-pen"
                :title="__('No instructions')"
              />
            </template>
          </div>
        </template>

        <template #summary>
          <RecordSummary
            :title="step.summary || step.step_id"
            :subtitle="[step.step_id, step.section].filter(Boolean).join(' · ')"
            icon="lucide-list-checks"
          >
            <template #badges>
              <Badge
                :theme="statusTheme(step.status)"
                :label="statusLabel(step.status)"
              />
              <Badge
                :theme="kindTheme(step.kind)"
                :label="kindLabel(step.kind)"
              />
            </template>
          </RecordSummary>
        </template>

        <template #side>
          <Section :label="__('Step')">
            <Field :label="__('Plan')">
              <RouterLink
                :to="{ name: 'plan', params: { name: planName } }"
                class="hover:underline"
                >{{ planTitle }}</RouterLink
              >
            </Field>
            <Field :label="__('Section')" :value="step.section" />
            <Field :label="__('Position')" :value="step.position" />
            <Field :label="__('Changes')" :value="step.target_doctype" />
            <Field :label="__('Requirements')" :value="step.requirement_ids" />
          </Section>
          <Section :label="__('Record')" :open="false">
            <Field
              :label="__('Updated')"
              :value="formatDateTime(step.modified)"
            />
            <Field :label="__('ID')" :value="step.name" mono />
          </Section>
        </template>
      </RecordLayout>
    </LoadState>
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { Badge } from "frappe-ui";
import { __ } from "../../boot";
import { getDoc, getDocWithPermissions } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import { formatDateTime, prettyJson } from "../../utils";
import {
  kindLabel,
  kindTheme,
  requirementIds,
  siteStateLabel,
  statusLabel,
  statusTheme,
} from "./stepStatus";
import CodeBlock from "../../components/CodeBlock.vue";
import Section from "../../components/Section.vue";
import EmptyState from "../../components/EmptyState.vue";
import Field from "../../components/Field.vue";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import LoadState from "../../components/LoadState.vue";
import RecordLayout from "../../components/RecordLayout.vue";
import RecordSummary from "../../components/RecordSummary.vue";

const route = useRoute();
const planName = computed(() => route.params.name);
const stepName = computed(() => route.params.step);

const loader = useLoader(
  () => getDocWithPermissions("Crema Setup Step", stepName.value),
  { immediate: false },
);
const plan = useLoader(() => getDoc("Crema Setup Plan", planName.value), {
  immediate: false,
});
watch(stepName, () => loader.load(), { immediate: true });
watch(planName, () => plan.load(), { immediate: true });

const step = computed(() =>
  loader.data.value?.doc?.name === stepName.value
    ? loader.data.value.doc
    : null,
);
const planTitle = computed(() => plan.data.value?.title || planName.value);
const tab = ref("changes");
const tabs = [
  {
    label: __("Proposed changes"),
    value: "changes",
    icon: "lucide-git-compare",
  },
  { label: __("From the client"), value: "source", icon: "lucide-quote" },
  {
    label: __("Instructions"),
    value: "instructions",
    icon: "lucide-notebook-pen",
  },
];
const changes = computed(() => step.value?.changes || []);

const quotes = computed(() => {
  const byId = new Map(
    (plan.data.value?.requirements || []).map((req) => [
      req.requirement_id,
      req,
    ]),
  );
  return requirementIds(step.value?.requirement_ids).map(
    (id) =>
      byId.get(id) || {
        requirement_id: id,
        requirement: "",
        quote: "",
        page: "",
      },
  );
});
</script>
