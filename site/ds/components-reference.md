

## installation (1 samples)

```html
<!DOCTYPE html>
<html lang="en" dir="ltr">
   <head>
      ...
      <link rel="stylesheet" href="https://ttspro.fonts.assets.tts.sa/latest/css/tts.icons.css">
      <link rel="stylesheet" href="https://admin-dashboard.assets.tts.sa/latest/css/tts.dashboard.css">
   </head>
   <body>

      ...

      <script src="https://cdnjs.cloudflare.com/ajax/libs/tinymce/6.8.5/tinymce.min.js"></script>
      <script src="https://admin-dashboard.assets.tts.sa/latest/js/tts.dashboard.js"></script>
   </body>
</html>
```


## structure (1 samples)

```html
<div class="card">
   <div class="card__header">Header</div>
    <div class="card__body">Body</div>
    <div class="card__footer card__footer--highlighted">Footer</div>
</div>
```


## header (2 samples)

```html
<div class="modal fade search-modal" id="search-modal" tabindex="-1" aria-labelledby="exampleModalLabel"
  aria-hidden="true">
  <div class="modal-dialog">
    <div class="modal-content">
      <div class="modal-body padding-sm text-center">
        <div class="input-group search-wrapper"><span class="spinner" id="search-loader"></span><span
            class="tticon-search input-group-text" id="search-icon"></span>
          <input class="form-control" id="modal-search-field" type="search" placeholder="بحث في لوحة التحكم.."
            autocomplete="off" /><span class="close-shortcut">esc</span>
        </div>
        <div class="search-results" id="search-results">
          <p class="search-results-placeholder" id="search-placeholder">اكتب كلمة البحث في الأعلى.</p>
          <p class="search-loading" id="search-loading">جاري تحميل البيانات...</p>
        </div>
        <ul class="seach-footer">
          <li><span class="tticon-hash shortcut-icon"></span><span class="shortcut-label">مفتاحية</span></li>
          <li><span class="tticon-arrow-up shortcut-icon"></span><span
              class="tticon-arrow-down shortcut-icon"></span><span class="shortcut-label">الانتقال</span></li>
          <li><span class="shortcut-text">enter</span><span class="shortcut-label">تنفيذ</span></li>
        </ul>
      </div>
    </div>
  </div>
</div>
<header class="header">
  <div class="container-fluid">
    <div class="header__content">
      <button class="header__search-button" type="button" data-bs-toggle="modal" data-bs-target="#search-modal"> <span
          class="tticon-search search-icon"> </span><span class="search-placeholder">ما الذي تبحث عنه؟</span><span
          class="search-shortcut">/</span></button>
      <ul class="header__menu">
        <li class="header__menu-item"><a class="header__menu-link" href="layout-01.html"> <span
              class="tticon-grid-vertical header__menu-icon"></span>تنسيق المنصة</a></li>
        <li class="header__menu-item"><a class="header__menu-link" href="setting-01.html"> <span
              class="tticon-gear header__menu-icon"></span>الإعدادات</a></li>
      </ul>
      <hr class="header__separator" />
      <ul class="header__icon-buttons">
        <li class="header__icon-button-item"><a class="header__icon-button-link" href="inbox.html"> <span
              class="tticon-inbox header__icon-button-icon"></span><span class="header__icon-button-number">4</span></a>
        </li>
        <li class="header__icon-button-it
```
```html
<!-- Usage Example -->
<DefaultHeader />
 
<!-- Vue Component Code Block -->
<template>
  <SearchModal v-model="showSearch" />
  <header class="header">
    <div class="container-fluid">
      <div class="header__content">
        <button class="header__search-button" @click="showSearch = true">
          <span class="tticon-search search-icon"> </span
          ><span class="search-placeholder">ما الذي تبحث عنه؟</span
          ><span class="search-shortcut">/</span>
        </button>
        <HeaderNav :routes="routes" />
        <hr class="header__separator" />
        <ul class="header__icon-buttons">
          <HeaderIconButton icon="tticon-inbox" number="4" route="inbox.html" />
          <li class="header__icon-button-item">
            <HeaderNotification />
          </li>
          <li class="header__icon-button-item">
            <button class="header__icon-button-link" @click="toggleTheme">
              <span class="tticon-moon-fill header__icon-button-icon d-light-inline"></span
              ><span class="tticon-sun-fill header__icon-button-icon d-dark-inline"></span>
            </button>
          </li>
        </ul>
        <HeaderAccountArea username="ahmet" email="[email protected]" :routes="userRoutes" />
      </div>
    </div>
  </header>
</template>
 
<script setup>
import { ref, onMounted } from 'vue'
import HeaderAccountArea from './HeaderAccountArea.vue'
import HeaderIconButton from './HeaderIconButton.vue'
import HeaderNav from './HeaderNav.vue'
import HeaderNotification from './HeaderNotification.vue'
import SearchModal from './HeaderSearchModal.vue'
 
// Search Modal state
const showSearch = ref(false)
 
// Theme logic
const theme = ref('light')
 
function getCurrentTheme() {
  const systemTheme = window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  return localStorage.getItem('tts.theme') || systemTheme
}
 
function loadTheme(t) {
  document.documentElement.setAttribute('color-scheme', t)
  theme.value = t
}
 
function toggleTheme() {
  const newTheme = theme.value === 'light' ? 'dark' : 'light'
  localStorage.setItem('tts.theme', newTheme)
  loadTheme(newTheme)
}
 
onMounted(() => {
  loadTheme(getCurrentTheme())
})
 
// Navigation & user routes
const routes = ref([
  { to: 'layout-01.html', icon: 'tticon-grid-vertical', label: 'تنسيق المنصة' },
  { to: 'setting-01.html', icon: 'tticon-gear', label: 'الإعدادات' },
])
 
const userRoutes = ref([
  { to: 'layout-01.html', icon: 'tticon-user', label: 'ت
```


## sidebar (4 samples)

```html
<div class="col-lg sidebar-col">
    <div class="offcanvas offcanvas-start sidebar-offcanvas" tabindex="-1" id="sidebar" aria-labelledby="offcanvasExampleLabel">
        <aside class="sidebar">
            <a class="sidebar__logo-area" href="index.html">
                <img class="sidebar__logo-img" src="images/logo.svg">
                <div class="sidebar__logo-info">
                    <span class="sidebar__logo-title">رقــمــن</span>
                    <span class="sidebar__logo-desc">
                        <span>مُعرّف المنصة :</span>
                        <span class="text-english">82384</span>
                    </span>
                </div>
                <button class="sidebar__close-btn" data-bs-dismiss="offcanvas" aria-label="Close">
                    <span class="tticon-x"></span>
                </button>
            </a>
            <div class="btn-group w-100" role="group" aria-label="Basic example">
                <a class="btn btn-secondary btn-lg" href="#!" target="_blank">
                    <span class="tticon-arrow-up-left-bold btn-icon"></span>
                    معاينة المنصة
                </a>
                <button class="btn btn-secondary btn-lg flex-grow-0" type="button" data-bs-toggle="tooltip" data-bs-title="نسخ" data-bs-offset="0,4">
                    <span class="tticon-copy-doc btn-icon"></span>
                </button>
            </div>
            <div class="sidebar__content">
                <ul class="sidebar__menu">
                    <li class="sidebar__menu-item sidebar__menu-item--active ${active1}">
                        <a class="sidebar__menu-link" href="index.html">
                            <span class="tticon-home-charts sidebar__menu-icon"></span>
                            لوحة القيادة
                        </a>
                    </li>
                    <li class="sidebar__menu-item ${active2}">
                        <a class="sidebar__menu-link" href="orders-01.html">
                            <span class="tticon-docs sidebar__menu-icon"></span>
                            الطلبات
                        </a>
                    </li>
                    <li class="sidebar__menu-item ${active3}">
                        <a class="sidebar__menu-link" href="services.html">
                            <span class="tticon-categories sidebar__menu-icon"></span>
                            إدارة الخدمات
                        </a>
                    </li>
                  
```
```html
<!-- Usage Example -->
<TheSidebarMenu :logo="logo" :title="title" :platform-id="platformId" />
<script setup>
import { ref } from 'vue'
const logo = ref('/images/logo-light.svg')
const title = ref('رقمن')
const platformId = ref('123421')
</script>
<!-- Vue Component Code Block -->
<template>
  <div class="col-lg sidebar-col">
    <div
      class="offcanvas offcanvas-start sidebar-offcanvas"
      :class="{ 'sidebar-col--classic': classic }"
      tabindex="-1"
      id="sidebar"
      aria-labelledby="offcanvasExampleLabel"
    >
      <aside class="sidebar">
        <div class="sidebar__logo-area">
          <img class="sidebar__logo-img" :src="logo" :alt="title" />
          <div class="sidebar__logo-info">
            <span class="sidebar__logo-title">{{ title }}</span>
            <span class="sidebar__logo-desc">مُعرّف المنصة : {{ platformId }}</span>
          </div>
          <button class="sidebar__close-btn" data-bs-dismiss="offcanvas" aria-label="Close">
            <span class="tticon-x"></span>
          </button>
        </div>
        <div class="btn-group w-100" role="group" aria-label="Basic example">
          <a class="btn btn-secondary btn-lg" target="_blank" href="/">
            <span class="tticon-arrow-up-left btn-icon"></span>معاينة المنصة
          </a>
          <button class="btn btn-secondary btn-lg flex-grow-0" @click="copyRootUrl" type="button">
            <span class="tticon-copy-doc btn-icon"></span>
          </button>
        </div>
        <div class="sidebar__content">
          <ul class="sidebar__menu">
            <TheSidebarMenuItem
              v-for="item in menuItems"
              :key="item.name"
              :to="item.path"
              :icon="item.meta.icon"
              :name="item.name"
              :title="item.meta.title"
              :is-url="item.isUrl"
              :is-active="item.name === route.name"
              :has-separator-after="item.meta.hasSeparatorAfter"
              :allowed-user-types="item.meta.allowedUserTypes"
            />
          </ul>
          <div class="sidebar__copyright-area">
            <span class="sidebar__copyright-text">
              <span class="text-english">© {{ new Date().getFullYear() }}</span>
              <span>{{ title }}</span>
            </span>
            <span class="sidebar__copyright-text">جميع الحقوق محفوظة.</span>
            <ul class="meta-list sidebar__meta-list">
              <li class="meta-list__item">
                <a class="meta
```
```html
<div class="col-lg sidebar-col sidebar-col--classic">
    <div class="offcanvas offcanvas-start sidebar-offcanvas" tabindex="-1" id="sidebar" aria-labelledby="offcanvasExampleLabel">
        <aside class="sidebar">
            <a class="sidebar__logo-area" href="index.html">
                <img class="sidebar__logo-img" src="images/logo-light.svg">
                <div class="sidebar__logo-info">
                    <span class="sidebar__logo-title">رقــمــن</span>
                    <span class="sidebar__logo-desc">
                        <span>مُعرّف المنصة :</span>
                        <span class="text-english">82384</span>
                    </span>
                </div>
                <button class="sidebar__close-btn" data-bs-dismiss="offcanvas" aria-label="Close">
                    <span class="tticon-x"></span>
                </button>
            </a>
            <div class="btn-group w-100" role="group" aria-label="Basic example">
                <a class="btn btn-secondary btn-lg" href="#!" target="_blank">
                    <span class="tticon-arrow-up-left btn-icon"></span>
                    معاينة المنصة
                </a>
                <button class="btn btn-secondary btn-lg flex-grow-0" type="button">
                    <span class="tticon-copy-doc btn-icon"></span>
                </button>
            </div>
            <ul class="sidebar__menu">
                <li class="sidebar__menu-item sidebar__menu-item--active">
                    <a class="sidebar__menu-link" href="index.html">
                        <span class="tticon-home-charts sidebar__menu-icon"></span>
                        لوحة القيادة
                    </a>
                </li>
                <li class="sidebar__menu-item">
                    <a class="sidebar__menu-link" href="orders-01.html">
                        <span class="tticon-docs sidebar__menu-icon"></span>
                        الطلبات
                    </a>
                </li>
                <li class="sidebar__menu-item">
                    <a class="sidebar__menu-link" href="services.html">
                        <span class="tticon-categories sidebar__menu-icon"></span>
                        إدارة الخدمات
                    </a>
                </li>
                <li class="sidebar__menu-item"><hr class="sidebar__menu-separator"></li>
                <li class="sidebar__menu-item">
                    <a class="sidebar__menu-link" href="users-01.html">
     
```
```html
<!-- Usage Example -->
<TheSidebarMenu :classic="true" :logo="logo" :title="title" :platform-id="platformId" />
<script setup>
import { ref } from 'vue'
const logo = ref('/images/logo-light.svg')
const title = ref('رقمن')
const platformId = ref('123421')
</script>
<!-- Vue Component Code Block -->
<template>
  <div class="col-lg sidebar-col">
    <div
      class="offcanvas offcanvas-start sidebar-offcanvas"
      :class="{ 'sidebar-col--classic': classic }"
      tabindex="-1"
      id="sidebar"
      aria-labelledby="offcanvasExampleLabel"
    >
      <aside class="sidebar">
        <div class="sidebar__logo-area">
          <img class="sidebar__logo-img" :src="logo" :alt="title" />
          <div class="sidebar__logo-info">
            <span class="sidebar__logo-title">{{ title }}</span>
            <span class="sidebar__logo-desc">مُعرّف المنصة : {{ platformId }}</span>
          </div>
          <button class="sidebar__close-btn" data-bs-dismiss="offcanvas" aria-label="Close">
            <span class="tticon-x"></span>
          </button>
        </div>
        <div class="btn-group w-100" role="group" aria-label="Basic example">
          <a class="btn btn-secondary btn-lg" target="_blank" href="/">
            <span class="tticon-arrow-up-left btn-icon"></span>معاينة المنصة
          </a>
          <button class="btn btn-secondary btn-lg flex-grow-0" @click="copyRootUrl" type="button">
            <span class="tticon-copy-doc btn-icon"></span>
          </button>
        </div>
        <div class="sidebar__content">
          <ul class="sidebar__menu">
            <TheSidebarMenuItem
              v-for="item in menuItems"
              :key="item.name"
              :to="item.path"
              :icon="item.meta.icon"
              :name="item.name"
              :title="item.meta.title"
              :is-url="item.isUrl"
              :is-active="item.name === route.name"
              :has-separator-after="item.meta.hasSeparatorAfter"
              :allowed-user-types="item.meta.allowedUserTypes"
            />
          </ul>
          <div class="sidebar__copyright-area">
            <span class="sidebar__copyright-text">
              <span class="text-english">© {{ new Date().getFullYear() }}</span>
              <span>{{ title }}</span>
            </span>
            <span class="sidebar__copyright-text">جميع الحقوق محفوظة.</span>
            <ul class="meta-list sidebar__meta-list">
              <li class="meta-list__item">
              
```


## statistics (8 samples)

```html

```
```html
<!-- Usage Example -->
<SummaryCard label="عملاء" :number="1549" />
<SummaryCard label="اجمالي الطلبات" :icon="image" :number="3841" />
 
<!-- Vue Component Code Block -->
<template>
    <div class="single-stats-widget">
      <div v-html="icon" class="single-stats-widget__icon"></div>
      <div class="single-stats-widget__content">
        <span class="single-stats-widget__number">{{ number }}</span>
        <span class="single-stats-widget__label">{{ label }}</span>
      </div>
    </div>
  </template>
  
  <script setup>
  defineProps({
    icon: String,
    label: String,
    number: Number,
  })
  </script>
```
```html

```
```html
<!-- Usage Example -->
<SegmentedCounter
    title="المستفيدين"
    :total="10000"
    :segments="[
        {
        label: 'قيد المراجعة',
        count: 3000,
        color: 'warning',
        },
        {
        label: 'قيد التنفيذ',
        count: 1549,
        color: 'primary',
        },
        {
        label: 'مكتلمة',
        count: 3841,
        color: 'danger',
        },
    ]"
/>
<!-- Vue Component Code Block -->
<template>
  <div class="stats-widget">
    <div class="row g-2 g-sm-4 g-md-0 justify-content-center">
      <div class="col-6 col-md-3 col-xl-4 col-xxl-5">
        <div class="stats-widget__item align-items-md-start">
          <div class="stats-widget__item-number">{{ total }}</div>
          <div class="stats-widget__item-label">{{ title }}</div>
        </div>
      </div>
 
      <div
        class="col-md"
        v-for="(segment, index) in normalizedSegments"
        :key="segment.label || index"
      >
        <div
          class="stats-widget__item"
          :class="{ 'stats-widget__item--with-arrow': index !== normalizedSegments.length - 1 }"
        >
          <div class="stats-widget__item-number">{{ segment.count }}</div>
          <span :class="['status', segment.color ? `status--${segment.color}` : 'status--info']">
            {{ segment.label }}
          </span>
        </div>
      </div>
    </div>
  </div>
</template>
 
<script setup>
import { computed } from 'vue'
 
const props = defineProps({
  title: String,
  total: Number,
  segments: {
    type: Array,
    default: () => [],
  },
})
 
const normalizedSegments = computed(() => props.segments || [])
</script>
```
```html

```
```html
<!-- Usage Example -->
<BarChart
    title="الجنس"
    desc="المستفيدين حسب الجنس"
    segment-one-title="الرجال"
    :segment-one-count="3841"
    segment-one-color="danger"
    segment-two-title="النساء"
    :segment-two-count="5000"
    :grow-percentage="20"
    />
<!-- Vue Component Code Block -->
<template>
  <div class="chart-widget">
    <div class="chart-widget__header">
      <div class="chart-widget__title">
        <span class="tticon-chevrons-horizontal-in"></span>
        {{ title }}
      </div>
      <div class="chart-widget__desc">{{ desc }}</div>
    </div>
    <div class="chart-widget__gender">
      <div class="chart-widget__gender-item">
        <div class="chart-widget__gender-title">
          <span
            :class="[
              segmentOneIcon,
              'chart-widget__gender-title-icon',
              `chart-widget__gender-title-icon--${segmentOneColor}`,
            ]"
          ></span>
          <span class="chart-widget__gender-title-label">{{ segmentOneTitle }}</span>
        </div>
        <span class="chart-widget__gender-percentage">{{ segmentOnePercentage }}%</span>
        <span class="chart-widget__gender-number">{{ segmentOneCount }}</span>
      </div>
      <div class="chart-widget__gender-item">
        <div class="chart-widget__gender-title">
          <span class="chart-widget__gender-title-label">{{ segmentTwoTitle }}</span>
          <span
            :class="[
              segmentTwoIcon,
              'chart-widget__gender-title-icon',
              `chart-widget__gender-title-icon--${segmentTwoColor}`,
            ]"
          ></span>
        </div>
        <span class="chart-widget__gender-percentage">{{ segmentTwoPercentage }}%</span>
        <span class="chart-widget__gender-number">{{ segmentTwoCount }}</span>
      </div>
    </div>
    <div class="chart-widget__bar-charts">
      <span
        class="chart-widget__bar-item"
        :class="`chart-widget__bar-item--${segmentOneColor}`"
        :style="{ width: `${segmentOnePercentage}%` }"
      ></span>
      <span
        class="chart-widget__bar-item"
        :class="`chart-widget__bar-item--${segmentTwoColor}`"
        :style="{ width: `${segmentTwoPercentage}%` }"
      ></span>
    </div>
    <div class="chart-widget__total">
      <span class="chart-widget__total-label">{{ totalTitle }}</span>
      <span
        v-if="growPercentage"
        class="chart-widget__total-percentage chart-widget__total-percentage--success"
      >
        +{
```


## table (10 samples)

```html
<table class="table align-middle">
  <thead>
    <tr>
      <th>#</th>
      <th>Column 1</th>
      <th>Column 2</th>
      <th>Column 3</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>1</td>
      <td>Data</td>
      <td>Data</td>
      <td>Data</td>
    </tr>
  </tbody>
</table>
```
```html
<!-- Usage Example -->
<BaseTable :data_options="dataOptions">
    <template #header>
        <tr>
        <th>ID</th>
        <th>Name</th>
        <th>Email</th>
        <th>Status</th>
        </tr>
    </template>
    <template #body>
        <tr>
        <td>3</td>
        <td>Alice Johnson</td>
        <td>[email protected]</td>
        <td>active</td>
        </tr>
        <tr>
        <td>4</td>
        <td>Bob Williams</td>
        <td>[email protected]</td>
        <td>inactive</td>
        </tr>
        <tr>
        <td>5</td>
        <td>Charlie Brown</td>
        <td>[email protected]</td>
        <td>active</td>
        </tr>
        <tr>
        <td>6</td>
        <td>Diana Miller</td>
        <td>[email protected]</td>
        <td>inactive</td>
        </tr>
    </template>
</BaseTable>
<!-- Vue Component Code Block -->
<template>
    <table class="table align-middle">
        <thead>
        <slot name="header"></slot>
        </thead>
        <tbody>
        <slot v-if="data_options?.source?.length" name="body"></slot>
        <empty-data-table v-else />
        </tbody>
    </table>
</template>
 
<script setup>
    import EmptyDataTable from './EmptyDataTable.vue'
    defineProps(['data_options'])
</script>
 
<! -- Empty data table component -->
<template>
  <tr>
    <td class="text-center text-body-sm text-subdued" colspan="100%">
      لم يتم العثور على أي سجلات.
    </td>
  </tr>
</template>
 
<script>
export default {
  name: 'EmptyDataTable',
  props: {
    dataOptions: {
      type: Object,
      default(rawProps) {
        return {
          source: [],
        }
      },
    },
    emptyMessage: {
      type: String,
      default: 'لا توجد نتائج',
    },
    subeEmptyMessage: {
      type: String,
      default: 'لا توجد نتائج',
    },
    hasAddBnt: {
      type: Boolean,
      default: false,
    },
    addBtnTitle: {
      type: String,
      default: 'إضافة جديد',
    },
    addBtnModalId: {
      type: String,
      default: '',
    },
  },
  computed: {
    // map getters here
  },
}
</script>
```
```html
<div class="table-wrapper">
  <div class="table-header d-flex justify-content-between align-items-center">
    <div class="input-group"><span class="tticon-search input-group-text"></span>
      <input class="form-control" type="search" placeholder="بحث داخل الحقول..." />
    </div>
    <div class="d-flex gap-2 align-items-center"><span class="spinner"></span>
      <div class="dropdown">
        <button class="btn btn-secondary btn-sm dropdown-toggle" type="button" data-bs-toggle="dropdown"
          aria-expanded="false"><span class="tticon-filter-light btn-icon"> </span><span>فلترة</span></button>
        <ul class="dropdown-menu dropdown-start">
          <li class="dropdown-header"> <span class="dropdown-title">اختر إجراء الفلترة</span></li>
          <li>
            <button class="dropdown-item dropdown-toggle submenu-open" data-bs-toggle="dropdown">الخدمة<span
                class="dropdown-end-area"> <span class="dropdown-number">2</span><span
                  class="dropdown-chevron tticon-chevron-left"></span></span></button>
            <ul class="dropdown-menu submenu" style="min-width: 230px">
              <li class="dropdown-header">
                <button class="submenu-close dropdown-toggle"> <span class="tticon-chevron-right"> </span>رجوع
                  للفلترة</button>
              </li>
              <li class="dropdown-search"> <span class="input-group"><span
                    class="tticon-search input-group-text"></span>
                  <input class="form-control" type="text" placeholder="بحث في الفلتر.." /></span></li>
              <li class="dropdown-checks"><span class="form-check dropdown-check-item">
                  <label class="form-label">
                    <input class="form-check-input" type="checkbox" value="" />خدمة توفير نقاط البيع
                  </label></span><span class="form-check dropdown-check-item">
                  <label class="form-label">
                    <input class="form-check-input" type="checkbox" value="" checked="checked" />خدمة صرف العلاج الدوائي
                  </label></span></li>
              <li class="dropdown-footer">
                <button class="btn btn-primary btn-sm">اعتماد</button>
                <button class="btn btn-secondary btn-sm">إعادة تعيين</button>
              </li>
            </ul>
          </li>
          <li>
            <button class="dropdown-item dropdown-toggle submenu-open" data-bs-toggle="dropdown">الحالة<span
                class="dropdown
```
```html
<!-- Usage Example -->
<DefaultTable
    :data_options="dataOptions"
    :total_items="totalItems"
    @perPageUpdated="updatePerPage"
    @search-filter="onSearch"
    @pageChanged="onPageChange"
    >
    <template #filter>
        <div class="dropdown">
        <button
            class="btn btn-secondary btn-sm dropdown-toggle"
            type="button"
            data-bs-toggle="dropdown"
            aria-expanded="false"
        >
            <span class="tticon-filter-light btn-icon"> </span><span>فلترة</span>
        </button>
        <ul class="dropdown-menu dropdown-start">
            <li class="dropdown-header">
            <span class="dropdown-title">اختر إجراء الفلترة</span>
            </li>
            <li>
            <button
                class="dropdown-item dropdown-toggle submenu-open"
                data-bs-toggle="dropdown"
            >
                الخدمة<span class="dropdown-end-area">
                <span class="dropdown-number">2</span
                ><span class="dropdown-chevron tticon-chevron-left"></span
                ></span>
            </button>
            <ul class="dropdown-menu submenu" style="min-width: 230px">
                <li class="dropdown-header">
                <button class="submenu-close dropdown-toggle">
                    <span class="tticon-chevron-right"> </span>رجوع للفلترة
                </button>
                </li>
                <li class="dropdown-search">
                <span class="input-group"
                    ><span class="tticon-search input-group-text"></span>
                    <input class="form-control" type="text" placeholder="بحث في الفلتر.."
                /></span>
                </li>
                <li class="dropdown-checks">
                <span class="form-check dropdown-check-item">
                    <label class="form-label">
                    <input class="form-check-input" type="checkbox" value="" />خدمة توفير
                    نقاط البيع
                    </label></span
                ><span class="form-check dropdown-check-item">
                    <label class="form-label">
                    <input
                        class="form-check-input"
                        type="checkbox"
                        value=""
                        checked="checked"
                    />خدمة صرف العلاج الدوائي
                    </label></span
                >
                </li>
                <li class="dropdown-footer">
           
```
```html
<div class="table-wrapper">
  <div class="table-header d-flex justify-content-between align-items-center">
    <div class="input-group"><span class="tticon-search input-group-text"></span>
      <input class="form-control" type="search" placeholder="بحث داخل الحقول..." />
    </div>
    <div class="d-flex gap-2 align-items-center">
      <div class="dropdown">
        <button class="btn btn-secondary btn-sm dropdown-toggle" type="button" data-bs-toggle="dropdown"
          aria-expanded="false"><span class="tticon-filter-light btn-icon"> </span><span>فلترة</span></button>
        <ul class="dropdown-menu dropdown-start">
          <li class="dropdown-header"> <span class="dropdown-title">اختر إجراء الفلترة</span></li>
          <li>
            <button class="dropdown-item dropdown-toggle submenu-open" data-bs-toggle="dropdown">الجنس<span
                class="dropdown-end-area"> <span class="dropdown-number">2</span><span
                  class="dropdown-chevron tticon-chevron-left"></span></span></button>
            <ul class="dropdown-menu submenu" style="min-width: 230px">
              <li class="dropdown-header">
                <button class="submenu-close dropdown-toggle"> <span class="tticon-chevron-right"> </span>رجوع
                  للفلترة</button>
              </li>
              <li class="dropdown-search"> <span class="input-group"><span
                    class="tticon-search input-group-text"></span>
                  <input class="form-control" type="text" placeholder="بحث في الفلتر.." /></span></li>
              <li class="dropdown-checks"><span class="form-check dropdown-check-item">
                  <label class="form-label">
                    <input class="form-check-input" type="checkbox" value="" checked="checked" />ذكر
                  </label></span><span class="form-check dropdown-check-item">
                  <label class="form-label">
                    <input class="form-check-input" type="checkbox" value="" />انثى
                  </label></span></li>
              <li class="dropdown-footer">
                <button class="btn btn-primary btn-sm">اعتماد</button>
                <button class="btn btn-secondary btn-sm">إعادة تعيين</button>
              </li>
            </ul>
          </li>
          <li>
            <button class="dropdown-item dropdown-toggle submenu-open" data-bs-toggle="dropdown">الحالة<span
                class="dropdown-end-area"> <span class="dropdown-number">1</span><span
           
```
```html
<!-- Usage Example -->
<DefaultTable
    :data_options="dataOptions"
    :total_items="totalItems"
    @perPageUpdated="updatePerPage"
    @search-filter="onSearch"
    @pageChanged="onPageChange"
    >
    <template #filter>
        <!-- Filter here -->
    </template>
    <template #buttons>
        <!-- Buttons here -->
    </template>
    <template #header>
        <!-- Header TR here -->
    </template>
    <template #body>
        <!-- Body TR here -->
    </template>
</DefaultTable>
 
<!-- Vue Component Code Block -->
<template>
    <div class="table-wrapper mt-4">
        <div class="table-header d-flex justify-content-between align-items-center">
        <div class="input-group">
            <span class="tticon-search input-group-text"></span>
            <input
            class="form-control"
            @input="emit('search-filter', filter)"
            v-model="filter.q"
            type="text"
            placeholder="بحث داخل الحقول..."
            />
        </div>
        <div class="d-flex gap-2 align-items-center">
            <slot name="filter"></slot>
            <slot name="buttons"></slot>
        </div>
        </div>
        <div class="overflow-scrolld">
        <table class="table align-middle">
            <thead>
            <slot name="header"></slot>
            </thead>
            <tbody>
            <slot v-if="data_options?.source?.length" name="body"></slot>
            <empty-data-table v-else />
            </tbody>
        </table>
        </div>
        <div class="table-footer">
        <paginate
            :prev-text="'‹'"
            :next-text="'›'"
            :page-count="Math.ceil(total_items / perPage)"
            :click-handler="nextPage"
            :container-class="'pagination'"
            :page-class="'pagination__item'"
            :page-link-class="'pagination__item-link'"
            :prev-class="'pagination__item pagination__item--prev'"
            :prev-link-class="'pagination__item-link'"
            :next-class="'pagination__item pagination__item--next'"
            :next-link-class="'pagination__item-link'"
            :active-class="'pagination__item--active'"
            :disabled-class="'pagination__item--disabled'"
            :break-view-class="'pagination__item'"
            :break-view-link-class="'pagination__item-dots'"
            :value="currentPage"
        >
        </paginate>
        <data-table-counter
            @update-per-page="updatePerPage"
            :per-page="perPag
```


## buttons (13 samples)

```html

```
```html
<!-- Usage Example -->
<Button
  btn-style="success"
  label="زر نوع button"
  :on-click="function"
/>
<!-- type a href -->
<Button
  type="a"
  btn-style="success"
  href="/components/alert"
  label="زر نوع a"
/>
<!-- Vue Component Code Block -->
<template>
  <a v-if="type === 'a'" :href="href" :class="buttonClasses" :aria-disabled="disabled">
    <span v-if="icon" :class="icon + ' btn-icon'"></span>
    {{ label }}
  </a>
 
  <button v-else type="button" :disabled="disabled" @click="onClick" :class="buttonClasses">
    <span v-if="icon" :class="icon + ' btn-icon'"></span>
    {{ label }}
  </button>
</template>
<script setup>
const props = defineProps({
  type: { type: String, default: 'button' },
  label: String,
  btnStyle: String,
  btnSize: String,
  href: String,
  icon: String,
  disabled: Boolean,
  onClick: Function,
})
 
const buttonClasses = [
  'btn',
  `btn-${props.btnStyle || 'btn-primary'}`,
  props.btnSize && `btn-${props.btnSize}`,
]
</script>
```
```html
<button class="btn {btn-style} {btn-size}" type="button">
    ....
</button>
```
```html

```
```html
<!-- Usage Example -->
<Button
  type="a"
  btn-style="success"
  btn-size="lg"
  href="/components/alert"
  label="زر نوع a"
/>
<Button
  type="a"
  btn-style="success"
  btn-size="sm"
  href="/components/alert"
  label="زر نوع a"
/>
<Button
  type="a"
  btn-style="success"
  btn-size="md"
  href="/components/alert"
  label="زر نوع a"
/>
<!-- Vue Component Code Block -->
<template>
  <a v-if="type === 'a'" :href="href" :class="buttonClasses" :aria-disabled="disabled">
    <span v-if="icon" :class="icon + ' btn-icon'"></span>
    {{ label }}
  </a>
 
  <button v-else type="button" :disabled="disabled" @click="onClick" :class="buttonClasses">
    <span v-if="icon" :class="icon + ' btn-icon'"></span>
    {{ label }}
  </button>
</template>
<script setup>
const props = defineProps({
  type: { type: String, default: 'button' },
  label: String,
  btnStyle: String,
  btnSize: String,
  href: String,
  icon: String,
  disabled: Boolean,
  onClick: Function,
})
 
const buttonClasses = [
  'btn',
  `btn-${props.btnStyle || 'btn-primary'}`,
  props.btnSize && `btn-${props.btnSize}`,
]
</script>
```
```html

```


## tabs (3 samples)

```html
<div class="js-simplebar">
    <ul class="nav">
        <li class="nav-item">
            <a class="nav-link active" aria-current="page" href="layout-01.html">إعدادات عامة</a>
        </li>
        <li class="nav-item">
            <a class="nav-link" href="layout-02.html">الواجهة الرئيسية</a>
        </li>
        <li class="nav-item">
            <a class="nav-link" href="layout-03.html">قائمة المنصة</a>
        </li>
        <li class="nav-item">
            <a class="nav-link" href="layout-04.html">الخدمات</a>
        </li>
    </ul>
</div>
```
```html

```
```html
<!-- Usage Example -->
<template>
  <DefaultTab
    v-model="activeTab"
    :tabs="[
      { label: 'إعدادات عامة', value: 'general' },
      { label: 'الواجهة الرئيسية', value: 'home' },
      { label: 'قائمة المنصة', value: 'menu' },
      { label: 'الخدمات', value: 'services' },
    ]"
  />
 
  <div class="tab-content mt-3">
    <div v-if="activeTab === 'general'">👑 إعدادات عامة</div>
    <div v-else-if="activeTab === 'home'">🏠 الواجهة الرئيسية</div>
    <div v-else-if="activeTab === 'menu'">📋 قائمة المنصة</div>
    <div v-else-if="activeTab === 'services'">🛠 الخدمات</div>
  </div>
</template>
 
<script setup>
import { ref } from 'vue'
const activeTab = ref('general')
</script>
 
<!-- Vue Component Code Block -->
<template>
  <div class="js-simplebar">
    <ul class="nav">
      <li v-for="(tab, index) in tabs" :key="index" class="nav-item">
        <a
          href="#"
          class="nav-link"
          :class="{ active: modelValue === tab.value }"
          @click.prevent="$emit('update:modelValue', tab.value)"
        >
          {{ tab.label }}
        </a>
      </li>
    </ul>
  </div>
</template>
 
<script setup>
defineProps({
  modelValue: String,
  tabs: {
    type: Array,
    default: () => [],
  },
})
 
defineEmits(['update:modelValue'])
</script>
```


## inputs (14 samples)

```html

```
```html
<!-- Usage Example -->
  <template>
  <DefaultInputField
      label="عنوان الحملة"
      placeholder="مثال: التبرع بـ نخلة في المدينة المنورة"
      v-model="campaignTitle"
      />
  </template>
  <script setup>
  import { ref } from 'vue'
  const campaignTitle = ref('')
  </script>
  <!-- Vue Component Code Block -->
  <template>
      <div class="mb-3">
      <label class="form-label">{{ label }}<span v-if="required" class="text-danger">*</span></label>
      <input
          :class="'form-control' + (className ? ' ' + className : '')"
          :type="type"
          :placeholder="placeholder"
          :value="modelValue"
          :required="required"
          @input="$emit('update:modelValue', $event.target.value)"
          :name="name"
          :id="id"
      />
      </div>
  </template>
  
  <script setup>
  defineProps({
      label: String,
      placeholder: String,
      type: {
      type: String,
      default: 'text',
      },
      modelValue: String,
      required: Boolean,
      className: String,
      name: String,
      id: String,
  })
  
  defineEmits(['update:modelValue'])
  </script>
```
```html

```
```html
<!-- Usage Example -->
<DefaultInputField
label="عنوان الحملة"
placeholder="مثال: التبرع بـ نخلة في المدينة المنورة"
v-model="campaignTitleRequired"
:required="true"
/>
<!-- Vue Component Code Block -->
<template>
<div class="mb-3">
  <label class="form-label">{{ label }}<span v-if="required" class="text-danger">*</span></label>
  <input
  :class="'form-control' + (className ? ' ' + className : '')"
  :type="type"
  :placeholder="placeholder"
  :value="modelValue"
  :required="required"
  @input="$emit('update:modelValue', $event.target.value)"
  :name="name"
  :id="id"
  />
</div>
</template>

<script setup>
defineProps({
label: String,
placeholder: String,
type: {
  type: String,
  default: 'text',
},
modelValue: String,
required: Boolean,
className: String,
name: String,
id: String,
})

defineEmits(['update:modelValue'])
</script>
```
```html

```
```html
<!-- Usage Example -->
<PasswordFieldWithProgress
label="كلمة المرور"
placeholder="ادخل كلمة المرور الجديدة."
v-model="password"
:required="true"
/>
<!-- Vue Component Code Block -->
<template>
<div class="input-group-end">
  <DefaultInputField
  :label="label"
  :type="isVisible ? 'text' : 'password'"
  class-name="text-english"
  :placeholder="placeholder"
  :required="required"
  v-model="password"
  :name="name"
  :id="id"
  />
  <button type="button" class="btn btn-sm btn-square" @click="toggleVisibility">
  <span :class="isVisible ? 'tticon-eye-slash' : 'tticon-eye'"></span>
  </button>
</div>

<div class="form-password-status mt-1" :class="strengthClass">
  حالة كلمة المرور: {{ strengthText }}
</div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import DefaultInputField from './DefaultInputField.vue'

const props = defineProps({
label: String,
placeholder: String,
modelValue: String,
required: Boolean,
name: String,
id: String,
})

const isVisible = ref(false)
const emit = defineEmits(['update:modelValue'])
const password = ref(props.modelValue || '')
// Sync local -> parent
watch(password, (val) => {
emit('update:modelValue', val)
})

// Sync parent -> local
watch(
() => props.modelValue,
(val) => {
  if (val !== password.value) {
  password.value = val
  }
},
)
function toggleVisibility() {
isVisible.value = !isVisible.value
}

// Basic strength logic — can be replaced with zxcvbn for better scoring
const strength = computed(() => {
const val = password.value
if (!val) return 'none'
if (val.length < 6) return 'weak'
if (/[a-z]/.test(val) && /[A-Z]/.test(val) && /\d/.test(val) && /[\W_]/.test(val)) {
  return 'strong'
}
return 'medium'
})

const strengthText = computed(() => {
switch (strength.value) {
  case 'weak':
  return 'ضعيفة'
  case 'medium':
  return 'متوسطة'
  case 'strong':
  return 'قوية جدا!'
  default:
  return ''
}
})

const strengthClass = computed(() => {
return {
  'form-password-status--danger': strength.value === 'weak',
  'form-password-status--warning': strength.value === 'medium',
  'form-password-status--success': strength.value === 'strong',
}
})
</script>
```


## select (5 samples)

```html
<select class="js-choices" aria-label="" dir="rtl" data-placeholder="اختر الدولة من القائمة">
  <option value="1">المملكة العربية السعودية</option>
  <option value="2">السودان</option>
  <option value="3">مصر</option>
  <option value="4">الجزائر</option>
</select>
```
```html

```
```html
<!-- Usage Example -->
<SingleSelect
  id="country-select"
  label="الدولة"
  placeholder="اختر الدولة من القائمة"
  v-model="selectedCountry"
  :required="true"
  :searchable="false"
  :options="[
    { value: '1', label: 'المملكة العربية السعودية' },
    { value: '2', label: 'السودان' },
    { value: '3', label: 'مصر' },
    { value: '4', label: 'الجزائر' },
  ]"
/>
<!-- Vue Component Code Block -->
<template>
  <div>
    <label class="form-label">{{ label }}</label>
    <select
      class="js-choices"
      :id="id"
      aria-label=""
      dir="rtl"
      :data-placeholder="placeholder"
      v-model="selectedValue"
      :required="required"
      :name="name"
    >
    </select>
  </div>
</template>

<script setup>
import { onMounted, ref, watch, nextTick } from 'vue'
import Choices from 'choices.js'

const props = defineProps({
  id: String,
  label: String,
  required: Boolean,
  modelValue: String,
  options: Array,
  searchable: Boolean,
  placeholder: String,
  name: String,
})

const emit = defineEmits(['update:modelValue'])

const selectedValue = ref(props.modelValue)

watch(selectedValue, (newValue) => {
  emit('update:modelValue', newValue)
})

onMounted(() => {
  nextTick(() => {
    const selectElement = document.querySelector(`#${props.id}`)
    if (selectElement) {
      const choicesInstance = new Choices(selectElement, {
        searchEnabled: props.searchable,
        itemSelectText: props.placeholder,
        removeItemButton: false,
        shouldSort: false,
      })

      choicesInstance.setChoices(
        props.options.map((option) => ({
          value: option.value,
          label: option.label,
          selected: option.value === selectedValue.value,
        })),
        'value',
        'label',
        false,
      )

      selectElement.addEventListener('change', (e) => {
        selectedValue.value = e.detail.value
      })
    }
  })
})
</script>
```
```html

```
```html
<!-- Usage Example -->
<MultiSelect
  id="choices-select"
  label="حدد الاجراءات"
  placeholder="حدد أكثر من إجراء..."
  v-model="selectedChoices"
  :required="true"
  :searchable="false"
  :options="[
    { value: '1', label: 'الاجراء الأول' },
    { value: '2', label: 'الاجراء الثاني' },
    { value: '3', label: 'الاجراء الثالث' },
    { value: '4', label: 'الاجراء الرابع' },
    { value: '5', label: 'الاجراء الخامس' },
  ]"
/>
<!-- Vue Component Code Block -->
<template>
  <div>
    <label class="form-label">{{ label }}</label>
    <select
      multiple
      class="js-choices-no-search"
      :id="id"
      aria-label=""
      dir="rtl"
      :data-placeholder="placeholder"
      v-model="selectedValue"
      :required="required"
      :name="name"
    >
    </select>
  </div>
</template>

<script setup>
import { onMounted, ref, watch, nextTick } from 'vue'
import Choices from 'choices.js'

const props = defineProps({
  id: String,
  label: String,
  required: Boolean,
  modelValue: Array,
  options: Array,
  searchable: Boolean,
  placeholder: String,
  name: String,
})

const emit = defineEmits(['update:modelValue'])

const selectedValue = ref([...(props.modelValue || [])])

watch(selectedValue, (newValue) => {
  emit('update:modelValue', newValue)
})

onMounted(() => {
  nextTick(() => {
    const selectElement = document.querySelector(`#${props.id}`)
    if (selectElement) {
      const choicesInstance = new Choices(selectElement, {
        searchEnabled: props.searchable,
        itemSelectText: '',
        shouldSort: false,
        removeItemButton: true,
      })

      choicesInstance.setChoices(
        props.options.map((option) => ({
          value: option.value,
          label: option.label,
          selected: selectedValue.value.includes(option.value),
        })),
        'value',
        'label',
        false,
      )

      selectElement.addEventListener('change', () => {
        const selectedOptions = Array.from(selectElement.selectedOptions).map((opt) => opt.value)
        selectedValue.value = selectedOptions
      })
    }
  })
})
</script>
```


## checks (8 samples)

```html
<div class="form-check">
    <input class="form-check-input" type="checkbox" value="" id="check-id-01">
    <label class="form-check-label" for="check-id-01">تفعيل التنبيهات</label>
</div>
```
```html
<label class="form-label">الجنس</label>
<div class="form-radio-group">
    <div class="form-check">
        <input class="form-check-input" type="radio" name="gender" id="male" checked>
        <label class="form-check-label" for="male">ذكر</label>
    </div>
    <div class="form-check">
        <input class="form-check-input" type="radio" name="gender" id="female">
        <label class="form-check-label" for="female">أنثى</label>
    </div>
</div>
```
```html

```
```html
<!-- Usage Example -->
<DefaultCheckbox v-model="checkboxzero" name="checkboxzero" id="checkboxzero" label="" />
// import { ref } from 'vue'
// const checkboxzero = ref(false)
 
<!-- Vue Component Code Block -->
<template>
  <div class="form-check">
    <input
      class="form-check-input"
      type="checkbox"
      :checked="modelValue"
      @change="$emit('update:modelValue', $event.target.checked)"
      :name="name"
      :id="id"
    />
    <label class="form-check-label" :for="id">{{ label }}</label>
  </div>
</template>

<script setup>
defineProps({
  label: String,
  modelValue: Boolean,
  name: String,
  id: String,
})

defineEmits(['update:modelValue'])
</script>
```
```html

```
```html
<!-- Usage Example -->
<DefaultCheckbox v-model="checkboxone" label="عرض في الصفحة الرئيسية" name="checkboxone" id="checkboxone" />
// import { ref } from 'vue'
// const checkboxone = ref(true)
 
<!-- Vue Component Code Block -->
<template>
  <div class="form-check">
    <input
      class="form-check-input"
      type="checkbox"
      :checked="modelValue"
      @change="$emit('update:modelValue', $event.target.checked)"
      :name="name"
      :id="id"
    />
    <label class="form-check-label" :for="id">{{ label }}</label>
  </div>
</template>

<script setup>
defineProps({
  label: String,
  modelValue: Boolean,
  name: String,
  id: String,
})

defineEmits(['update:modelValue'])
</script>
```


## toggle (5 samples)

```html
<div class="form-check form-switch">
    <input class="form-check-input" type="checkbox" role="switch">
</div>
```
```html

```
```html
<!-- Usage Example -->
<div class="mb-3">
  <DefaultToggle v-model="lgIsEnabled" size="lg" label="large" id="featureToggle" />
</div>
<div class="mb-3">
  <DefaultToggle v-model="mdIsEnabled" size="md" label="medium" id="featureToggle" />
</div>
<div class="mb-3">
  <DefaultToggle v-model="smIsEnabled" size="sm" label="small" id="featureToggle" />
</div>
<!-- Vue Component Code Block -->
<template>
  <div class="form-check form-switch">
    <input
      :disabled="disabled"
      class="form-check-input"
      :class="size ? 'form-check-input-' + size : ''"
      type="checkbox"
      role="switch"
      :id="id"
      :checked="modelValue"
      @change="$emit('update:modelValue', $event.target.checked)"
    />
    <label v-if="label" class="form-check-label" :for="id">{{ label }}</label>
  </div>
</template>
<script setup>
defineProps({
  modelValue: Boolean,
  label: String,
  id: String,
  size: String,
  disabled: Boolean,
})
 
defineEmits(['update:modelValue'])
</script>
```
```html

```
```html
<!-- Usage Example -->
  <DefaultToggle v-model="disabledIsEnabled" size="lg" :disabled="true" label="تفعيل الميزة" id="featureToggle" />
<!-- Vue Component Code Block -->
<template>
  <div class="form-check form-switch">
    <input
      :disabled="disabled"
      class="form-check-input"
      :class="size ? 'form-check-input-' + size : ''"
      type="checkbox"
      role="switch"
      :id="id"
      :checked="modelValue"
      @change="$emit('update:modelValue', $event.target.checked)"
    />
    <label v-if="label" class="form-check-label" :for="id">{{ label }}</label>
  </div>
</template>
<script setup>
defineProps({
  modelValue: Boolean,
  label: String,
  id: String,
  size: String,
  disabled: Boolean,
})
 
defineEmits(['update:modelValue'])
</script>
```


## empty (4 samples)

```html

```
```html
<!-- Usage Example -->
<DefaultEmpty
    title="لا توجد بيانات متوفرة حاليًا"
    desc="لا توجد طلبات حالياً، يرجى التحقق من الخدمات و التحديثات أو إضافة خدمات للمنصة."
/>
 
<!-- Vue Component Code Block -->
<template>
  <section class="empty-section">
    <img class="empty-section__banner d-light-block" src="/images/folder.svg" alt="" />
    <img class="empty-section__banner d-dark-block" src="/images/folder-dark.svg" alt="" />
    <h1 class="empty-section__title">{{ title }}</h1>
    <p class="empty-section__desc">
      {{ desc }}
    </p>
    <button
      v-if="actionText && actionFunction"
      class="btn btn-primary mt-3"
      type="button"
      data-bs-toggle="modal"
      data-bs-target="#new-user-st1-modal"
      @click="actionFunction"
    >
      <span class="tticon-plus-bold btn-icon"></span> {{ actionText }}
    </button>
    <img class="empty-section__bg d-light-inline" src="/images/table-row-placeholder.svg" alt="" />
    <img
      class="empty-section__bg d-dark-inline"
      src="/images/table-row-placeholder-dark.svg"
      alt=""
    />
  </section>
</template>
 
<script setup>
defineProps({
  title: String,
  desc: String,
  actionText: String,
  actionFunction: Function,
})
</script>
```
```html

```
```html
<!-- Usage Example -->
<DefaultEmpty
    title="لا يوجد مستفيدين حاليًا"
    desc="لا يوجد أي مستفيد حالياً، يرجى التحقق من التحديثات أو إضافة مستفيد جديد للمنصة."
    actionText="مستفيد جديد"
    :actionFunction="showAlert"
/>
 
<!-- Vue Component Code Block -->
<template>
  <section class="empty-section">
    <img class="empty-section__banner d-light-block" src="/images/folder.svg" alt="" />
    <img class="empty-section__banner d-dark-block" src="/images/folder-dark.svg" alt="" />
    <h1 class="empty-section__title">{{ title }}</h1>
    <p class="empty-section__desc">
      {{ desc }}
    </p>
    <button
      v-if="actionText && actionFunction"
      class="btn btn-primary mt-3"
      type="button"
      data-bs-toggle="modal"
      data-bs-target="#new-user-st1-modal"
      @click="actionFunction"
    >
      <span class="tticon-plus-bold btn-icon"></span> {{ actionText }}
    </button>
    <img class="empty-section__bg d-light-inline" src="/images/table-row-placeholder.svg" alt="" />
    <img
      class="empty-section__bg d-dark-inline"
      src="/images/table-row-placeholder-dark.svg"
      alt=""
    />
  </section>
</template>
 
<script setup>
defineProps({
  title: String,
  desc: String,
  actionText: String,
  actionFunction: Function,
})
</script>
```


## modal (13 samples)

```html
<div class="modal fade" id="modal-id" tabindex="-1" aria-labelledby="exampleModalLabel" aria-hidden="true">
    <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content">
            <div class="modal-body text-center">
                <button class="btn btn-sm btn-square modal-close-btn" data-bs-dismiss="modal" aria-label="Close">
                    <span class="tticon-x btn-icon"></span>
                </button>
                <img class="modal-icon" src="images/alert-3d-icon.svg" alt=""/>
                <span class="d-block mb-2">
                    <span>الوصف هنا</span>
                </span>
                <h5 class="modal-title">العنوان هنا</h5>
                <p>هذا النص هو مثال لنص يمكن أن يستبدل في نفس المساحة، لقد تم توليد هذا النص.</p>
                <div class="d-flex gap-2">
                    <button class="btn btn-primary w-50">تأكيد</button>
                    <button class="btn btn-white w-50" data-bs-dismiss="modal" aria-label="Close">تراجع</button>
                </div>
            </div>
        </div>
    </div>
</div>
```
```html

```
```html
<!-- Usage Example -->
<button class="btn btn-dark" data-bs-toggle="modal" data-bs-target="#question-modal">
  نافذة تأكيد!
</button>
<button class="btn btn-danger" data-bs-toggle="modal" data-bs-target="#warning-modal">
  نافذة حذف!
</button>
 
<DefaultModal
  type="question"
  id="question-modal"
  title="هل ترغب في المتابعة؟"
  message="يرجى تأكيد رغبتك في تنفيذ هذه العملية. يمكنك التراجع في أي وقت."
  confirmText="متابعة"
  cancelText="الغاء"
/>
```
```html

```
```html
<!-- Usage Example -->
<button class="btn btn-dark" data-bs-toggle="modal" data-bs-target="#success-modal">
  success
</button>
```
```html

```


## alert (3 samples)

```html

```
```html
<!-- Usage Example -->
<Alert
type="danger"
message="اذا لم يتم تحديد اياً من الخدمات، سيقوم النظام بتحديد الخدمات الاكثر طلباً"
/>

<!-- Vue Component Code Block -->
<template>
<div :class="'mb3 alert alert-' + (type ? type : 'success')">
  {{ message }}
</div>
</template>

<script setup>
defineProps({
type: String,
message: String,
})
</script>
```
```html

```


## toast (3 samples)

```html
<div class="tt-toast-list">
    <div class="tt-toast-list__item">
        <span class="tt-toast-list__content">
            <span class="tticon-check-bold tt-toast-list__main-icon"></span>
            تم حذف الرسالة بنجاح!
        </span>
        <button class="btn btn-primary tt-toast-list__close-btn">إغلاق</button>
    </div>
    <div class="tt-toast-list__item">
        <span class="tt-toast-list__content">
            <span class="tticon-check-bold tt-toast-list__main-icon"></span>
            تم إرسال الرسالة إلى “عبدالله الشمري”
        </span>
        <button class="btn btn-primary tt-toast-list__close-btn">إغلاق</button>
    </div>
    <div class="tt-toast-list__item">
        <span class="tt-toast-list__content">
            <span class="tticon-check-bold tt-toast-list__main-icon"></span>
            تم إعادة توجيه الرسالة إلى “أحمد العنزي”
        </span>
        <button class="btn btn-primary tt-toast-list__close-btn">إغلاق</button>
    </div>
</div>
```
```html

```
```html
<!-- Usage Example -->
<DefaultToast message="تمت العملية بنجاح" />
<!-- Vue Component Code Block -->
<template>
  <div v-if="visible" class="tt-toast-list">
    <div class="tt-toast-list__item">
      <span class="tt-toast-list__content">
        <span class="tticon-check-bold tt-toast-list__main-icon"></span>
        {{ message }}
      </span>
      <button class="btn btn-primary tt-toast-list__close-btn" @click="visible = false">
        إغلاق
      </button>
    </div>
  </div>
</template>
<script setup>
import { ref } from 'vue'
 
defineProps({ message: String })
 
const visible = ref(true)
</script>
```


## pagination (3 samples)

```html

```
```html
<paginate
  :prev-text="'‹'"
  :next-text="'›'"
  :page-count="20"
  :click-handler="functionName"
  :container-class="'pagination'"
  :page-class="'pagination__item'"
  :page-link-class="'pagination__item-link'"
  :prev-class="'pagination__item pagination__item--prev'"
  :prev-link-class="'pagination__item-link'"
  :next-class="'pagination__item pagination__item--next'"
  :next-link-class="'pagination__item-link'"
  :active-class="'pagination__item--active'"
  :disabled-class="'pagination__item--disabled'"
  :break-view-class="'pagination__item'"
  :break-view-link-class="'pagination__item-dots'"
>
</paginate>
<script setup>
  import Paginate from 'vuejs-paginate-next'
</script>
```
```html
<ul class="pagination">
    <li class="pagination__item pagination__item--disabled pagination__item--prev">
        <a class="pagination__item-link" href="#!"><span class="pagination__item-icon tticon-chevron-right"></span></a>
    </li>
    <li class="pagination__item pagination__item--active">
        <a class="pagination__item-link" href="#!">1</a>
    </li>
    <li class="pagination__item">
        <a class="pagination__item-link" href="#!">2</a>
    </li>
    <li class="pagination__item">
        <a class="pagination__item-link" href="#!">3</a>
    </li>
    <li class="pagination__item">
        <span class="pagination__item-dots">...</span>
    </li>
    <li class="pagination__item">
        <a class="pagination__item-link" href="#!">12</a>
    </li>
    <li class="pagination__item pagination__item--next">
        <a class="pagination__item-link" href="#!"><span class="pagination__item-icon tticon-chevron-left"></span></a>
    </li>
</ul>
```


## dropdowns (4 samples)

```html

```
```html
<!-- Usage Example -->
<StandardDropdown header="اختر عملية" :items="standardList" />
<script setup>
import { ref } from 'vue'
const standardList = ref([
  { label: 'التفاصيل', icon: 'tticon-eye', link: '/details' },
  { label: 'الخدمة', icon: 'tticon-link', link: '/service' },
  { label: 'تحرير', icon: 'tticon-pen', link: '/edit' },
  { label: 'تحميل', icon: 'tticon-download', link: '/download' },
])
</script>
<!-- Vue Component Code Block -->
<template>
  <div class="dropdown">
    <button
      class="btn btn-square dropdown-toggle"
      type="button"
      data-bs-toggle="dropdown"
      aria-expanded="false"
      data-boundary="viewport"
    >
      <span class="tticon-dots-horizontal-bold btn-icon"></span>
    </button>
 
    <ul class="dropdown-menu dropdown-start">
      <li class="dropdown-header" v-if="header">
        <span>{{ header }}</span>
      </li>
 
      <li v-for="(item, index) in items" :key="index">
        <a
          class="dropdown-item"
          :href="item.link || '#!'"
          @click.prevent="item.onClick && item.onClick()"
        >
          <span :class="[item.icon, 'dropdown-icon']" v-if="item.icon"></span>
          {{ item.label }}
        </a>
      </li>
    </ul>
  </div>
</template>
<script setup>
defineProps({
  items: {
    type: Array,
    default: () => [],
  },
  header: {
    type: String,
    default: '',
  },
})
</script>
```
```html

```
```html
<!-- Usage Example -->
<NestedDropdown
  label="فلترة"
  label-icon="tticon-filter-light"
  header="اختر عملية"
  :items="nestedList"
  @update="onUpdateFilter"
/>
<script setup>
import { ref } from 'vue'
const nestedList = ref([
  {
    label: 'الخدمة',
    selectedCount: 2,
    type: 'checkboxes',
    options: [
      { label: 'خدمة توفير نقاط البيع', value: 'pos' },
      { label: 'خدمة صرف العلاج الدوائي', value: 'medicine', checked: true },
    ],
  },
  {
    label: 'الحالة',
    selectedCount: 1,
    type: 'checkboxes',
    options: [
      { label: 'قيد المراجعة', value: 'review' },
      { label: 'قيد التنفيذ', value: 'in_progress', checked: true },
      { label: 'مكتملة', value: 'completed' },
      { label: 'تجربة سريعة', value: 'test' },
    ],
  },
  {
    label: 'النطاق الزمني',
    type: 'datepicker',
  },
])
const onUpdateFilter = ({ filter, value, checked }) => {
  console.log(filter, value, checked)
}
</script>
```


## tooltip (3 samples)

```html
<button class="btn btn-secondary" type="button" data-bs-toggle="tooltip" data-bs-title="نسخ">
    <span class="tticon-copy-doc btn-icon"></span>
</button>
```
```html

```
```html
<!-- Usage Example -->
<DefaultTooltip message="right" placement="right">right</DefaultTooltip>
<DefaultTooltip message="top" placement="top">top</DefaultTooltip>
<DefaultTooltip message="bottom" placement="bottom">bottom</DefaultTooltip>
<DefaultTooltip message="left" placement="left">left</DefaultTooltip>
<!-- Vue Component Code Block -->
<template>
  <button
    :class="'btn ' + className"
    type="button"
    :data-bs-toggle="'tooltip'"
    :data-bs-title="message"
    ref="tooltipBtn"
    :data-bs-placement="placement"
  >
    <slot />
  </button>
</template>
<script setup>
import { Tooltip } from 'bootstrap'
import { onMounted, ref } from 'vue'
 
defineProps({
  message: String,
  placement: {
    type: String,
    default: 'top',
  },
  className: {
    type: String,
    default: 'btn-secondary',
  },
})
 
const tooltipBtn = ref(null)
 
onMounted(() => {
  if (tooltipBtn.value) {
    new Tooltip(tooltipBtn.value)
  }
})
</script>
```