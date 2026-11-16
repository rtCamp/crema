<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <LayoutHeader
      :crumbs="[
        {
          label: doc ? doc.tool || name : name,
          route: { name: 'activity-entry', params: { name } },
        },
      ]"
    >
      <template #right-header>
        <Badge
          v-if="doc"
          size="lg"
          :theme="resultTheme(doc.result)"
          :label="resultLabel(doc.result)"
        />
      </template>
    </LayoutHeader>
    <LoadState
      :loading="loader.loading.value && !doc"
      :error="doc ? null : loader.error.value"
      @retry="loader.load()"
    >
      <RecordLayout
        v-if="doc"
        v-model="tab"
        :tabs="tabs"
        :record-id="doc.name"
        mono-id
      >
        <template #tab="{ tab: current }">
          <div class="px-3 py-4 sm:px-8 sm:py-6">
            <EmptyState
              v-if="current === 'empty'"
              class="py-16"
              icon="lucide-file-text"
              :title="__('Nothing more was logged for this call')"
            />
            <p
              v-else-if="current === 'message'"
              class="whitespace-pre-wrap text-p-base text-ink-gray-8"
            >
              {{ doc.message }}
            </p>
            <CodeBlock v-else :text="prettyJson(doc[current])" />
          </div>
        </template>

        <template #summary>
          <RecordSummary
            :title="doc.tool"
            :subtitle="formatDateTime(doc.creation)"
            icon="lucide-wrench"
            mono
          >
            <template #badges>
              <Badge
                :theme="kindTheme(doc.kind)"
                :label="kindLabel(doc.kind)"
              />
              <Badge
                :theme="resultTheme(doc.result)"
                :label="resultLabel(doc.result)"
              />
            </template>
          </RecordSummary>
        </template>

        <template #side>
          <Section :label="__('Call')">
            <Field :label="__('User')">
              <RouterLink
                v-if="doc.user && can('access')"
                :to="{ name: 'access-user', params: { user: doc.user } }"
                class="underline-offset-2 hover:underline"
              >
                {{ doc.user }}
              </RouterLink>
              <template v-else>{{ display(doc.user) }}</template>
            </Field>
            <Field :label="__('Client')" :value="doc.client" />
            <Field :label="__('Client ID')" :value="doc.client_id" mono />
            <Field :label="__('Record')" :value="recordLabel" />
          </Section>
          <Section :label="__('Outcome')">
            <Field :label="__('Blocked at')" :value="doc.gate" />
            <Field
              :label="__('Time taken')"
              :value="
                doc.duration_ms === null
                  ? null
                  : __('{0} ms', [doc.duration_ms])
              "
            />
            <Field
              :label="__('Response')"
              :value="
                doc.response_bytes === null
                  ? null
                  : __('{0} bytes', [doc.response_bytes])
              "
            />
            <Field :label="__('Confirmation')" :value="doc.confirmation" mono />
            <Field :label="__('Undone by')" :value="doc.undone_by" mono />
          </Section>
          <Section v-if="doc.plan" :label="__('Plan')">
            <Field :label="__('Plan')" :value="doc.plan" mono />
            <Field :label="__('Step')" :value="doc.plan_step" />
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
import { __, can } from "../../boot";
import { getDocWithPermissions } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import {
  display,
  formatDateTime,
  kindLabel,
  kindTheme,
  prettyJson,
  resultLabel,
  resultTheme,
} from "../../utils";
import CodeBlock from "../../components/CodeBlock.vue";
import EmptyState from "../../components/EmptyState.vue";
import Field from "../../components/Field.vue";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import LoadState from "../../components/LoadState.vue";
import RecordLayout from "../../components/RecordLayout.vue";
import RecordSummary from "../../components/RecordSummary.vue";
import Section from "../../components/Section.vue";

const route = useRoute();
const name = computed(() => route.params.name);
const loader = useLoader(
  () => getDocWithPermissions("Crema Action Log", name.value),
  { immediate: false },
);
watch(name, () => loader.load(), { immediate: true });

const doc = computed(() =>
  loader.data.value?.doc?.name === name.value ? loader.data.value.doc : null,
);
const recordLabel = computed(() =>
  doc.value?.ref_doctype
    ? `${doc.value.ref_doctype} ${doc.value.ref_name || ""}`.trim()
    : null,
);

const tabs = computed(() => {
  const list = [
    { label: __("Message"), value: "message", icon: "lucide-message-square" },
    { label: __("Arguments"), value: "arguments", icon: "lucide-braces" },
    { label: __("Undo data"), value: "undo", icon: "lucide-undo-2" },
  ].filter((item) => doc.value && doc.value[item.value]);
  return list.length ? list : [{ label: __("Details"), value: "empty" }];
});
const tab = ref("");
</script>
