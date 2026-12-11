/* 前端公共工具：Ajax 封装、提示、字段错误、确认弹窗 */

window.PK = (function () {
    const tokenInput = document.querySelector('input[name="csrfmiddlewaretoken"]');
    const csrfToken = tokenInput ? tokenInput.value : '';

    function toast(message, type) {
        type = type || 'success';
        const colors = {
            success: 'text-bg-success',
            error: 'text-bg-danger',
            warning: 'text-bg-warning',
            info: 'text-bg-primary'
        };
        const wrapper = document.createElement('div');
        wrapper.className = 'toast align-items-center border-0 ' + (colors[type] || colors.success);
        wrapper.setAttribute('role', 'alert');
        wrapper.innerHTML =
            '<div class="d-flex"><div class="toast-body">' + escapeHtml(message || '') + '</div>' +
            '<button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div>';
        document.getElementById('toastArea').appendChild(wrapper);
        const toastObj = new bootstrap.Toast(wrapper, { delay: 3200 });
        toastObj.show();
        wrapper.addEventListener('hidden.bs.toast', function () { wrapper.remove(); });
    }

    function escapeHtml(text) {
        return String(text == null ? '' : text)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    async function parseResponse(response) {
        const text = await response.text();
        let data;
        try {
            data = JSON.parse(text);
        } catch (e) {
            throw new Error('服务器返回了非 JSON 内容（HTTP ' + response.status + '）');
        }
        return data;
    }

    /**
     * 统一请求：自动带 CSRF，统一处理 {status, data, error}
     * options: { method, formData, params, silent }
     */
    async function request(url, options) {
        options = options || {};
        let target = url;
        if (options.params) {
            const query = new URLSearchParams();
            Object.keys(options.params).forEach(function (key) {
                const value = options.params[key];
                if (value !== '' && value !== null && value !== undefined) query.append(key, value);
            });
            const qs = query.toString();
            if (qs) target += (target.indexOf('?') >= 0 ? '&' : '?') + qs;
        }

        const config = {
            method: options.method || 'GET',
            headers: { 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' }
        };
        if (options.formData) config.body = options.formData;

        let response;
        try {
            response = await fetch(target, config);
        } catch (e) {
            const result = { status: false, error: '网络请求失败，请检查服务是否启动', data: null, errors: {} };
            if (!options.silent) toast(result.error, 'error');
            return result;
        }
        let payload;
        try {
            payload = await parseResponse(response);
        } catch (e) {
            if (response.status === 403) {
                payload = { status: false, error: '页面已过期（CSRF 校验失败），请刷新后重试', data: null, errors: {} };
            } else {
                payload = { status: false, error: e.message || '请求失败', data: null, errors: {} };
            }
        }
        if (!options.silent && payload.status === false && payload.error && !Object.keys(payload.errors || {}).length) {
            toast(payload.error, 'error');
        }
        return payload;
    }

    /** 把普通对象转成 FormData（支持 File） */
    function toFormData(data) {
        const formData = new FormData();
        Object.keys(data || {}).forEach(function (key) {
            const value = data[key];
            if (value === null || value === undefined) return;
            if (value instanceof File || value instanceof Blob) {
                formData.append(key, value, value.name || 'capture.jpg');
            } else {
                formData.append(key, value);
            }
        });
        return formData;
    }

    function post(url, data, options) {
        options = options || {};
        options.method = 'POST';
        options.formData = data instanceof FormData ? data : toFormData(data);
        return request(url, options);
    }

    function get(url, params, options) {
        options = options || {};
        options.params = params;
        return request(url, options);
    }

    /** 清理表单里的错误提示 */
    function clearErrors(form) {
        if (!form) return;
        form.querySelectorAll('.is-invalid').forEach(function (el) { el.classList.remove('is-invalid'); });
        form.querySelectorAll('.invalid-feedback.js-error').forEach(function (el) { el.remove(); });
    }

    /** 后端返回的 {"字段": ["消息"]} 显示在对应输入框下方 */
    function showErrors(form, errors) {
        if (!form || !errors) return;
        clearErrors(form);
        Object.keys(errors).forEach(function (field) {
            const input = form.querySelector('[name="' + field + '"]');
            const message = (errors[field] || []).join('；');
            if (!input) {
                toast(message, 'error');
                return;
            }
            input.classList.add('is-invalid');
            const div = document.createElement('div');
            div.className = 'invalid-feedback js-error';
            div.textContent = message;
            if (input.closest('.input-group')) {
                input.closest('.input-group').insertAdjacentElement('afterend', div);
            } else {
                input.insertAdjacentElement('afterend', div);
            }
        });
    }

    /** 二次确认，返回 Promise<boolean> */
    function confirmAction(message, title) {
        return new Promise(function (resolve) {
            const modalEl = document.getElementById('confirmModal');
            if (!modalEl) { resolve(window.confirm(message)); return; }
            document.getElementById('confirmText').textContent = message;
            document.getElementById('confirmTitle').textContent = title || '操作确认';
            const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
            let decided = false;
            const okBtn = document.getElementById('confirmOk');
            function onOk() { decided = true; modal.hide(); resolve(true); }
            function onHidden() {
                okBtn.removeEventListener('click', onOk);
                modalEl.removeEventListener('hidden.bs.modal', onHidden);
                if (!decided) resolve(false);
            }
            okBtn.addEventListener('click', onOk);
            modalEl.addEventListener('hidden.bs.modal', onHidden);
            modal.show();
        });
    }

    function money(value) {
        const number = Number(value || 0);
        return number.toFixed(2);
    }

    function statusClass(status) {
        return 'status-badge status-' + status;
    }

    function debounce(fn, delay) {
        let timer = null;
        return function () {
            const args = arguments;
            clearTimeout(timer);
            timer = setTimeout(function () { fn.apply(null, args); }, delay || 300);
        };
    }

    /** 车牌格式校验（与后端 PLATE_REGEX 保持一致） */
    const PROVINCES = '京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领';
    function checkPlate(plate) {
        if (!plate) return false;
        const value = String(plate).replace(/[\s\-·.]/g, '').toUpperCase();
        const regex = new RegExp('^[' + PROVINCES + '][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9挂学警港澳]$');
        return regex.test(value);
    }

    /** 刷新导航栏上"待处理异常"角标 */
    async function refreshAnomalyBadge() {
        const badge = document.getElementById('navAnomalyBadge');
        if (!badge) return;
        const result = await get('/api/anomalies/', { status: 'pending', page_size: 1 }, { silent: true });
        if (result.status) {
            const total = (result.data && result.data.pending_total) || 0;
            badge.textContent = total > 99 ? '99+' : total;
            badge.classList.toggle('d-none', total === 0);
        }
    }

    /** 分页条渲染：容器 id + 分页信息 + 点击回调 */
    function renderPager(container, pageData, onGo) {
        const box = typeof container === 'string' ? document.getElementById(container) : container;
        if (!box) return;
        const page = pageData.page || 1;
        const pages = pageData.pages || 1;
        const total = pageData.total || 0;
        let html = '<div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mt-3">';
        html += '<div class="mini-note">共 ' + total + ' 条，第 ' + page + '/' + pages + ' 页</div>';
        html += '<ul class="pagination pagination-sm mb-0">';
        html += '<li class="page-item ' + (page <= 1 ? 'disabled' : '') + '"><a class="page-link" href="#" data-page="' + (page - 1) + '">上一页</a></li>';
        const start = Math.max(1, page - 2);
        const end = Math.min(pages, start + 4);
        for (let i = start; i <= end; i++) {
            html += '<li class="page-item ' + (i === page ? 'active' : '') + '"><a class="page-link" href="#" data-page="' + i + '">' + i + '</a></li>';
        }
        html += '<li class="page-item ' + (page >= pages ? 'disabled' : '') + '"><a class="page-link" href="#" data-page="' + (page + 1) + '">下一页</a></li>';
        html += '</ul></div>';
        box.innerHTML = html;
        box.querySelectorAll('a.page-link').forEach(function (link) {
            link.addEventListener('click', function (event) {
                event.preventDefault();
                if (this.parentElement.classList.contains('disabled')) return;
                const target = parseInt(this.dataset.page, 10);
                if (target >= 1 && target <= pages && target !== page) onGo(target);
            });
        });
    }

    document.addEventListener('DOMContentLoaded', function () {
        refreshAnomalyBadge();
    });

    return {
        csrfToken: csrfToken,
        request: request,
        get: get,
        post: post,
        toFormData: toFormData,
        toast: toast,
        escapeHtml: escapeHtml,
        clearErrors: clearErrors,
        showErrors: showErrors,
        confirm: confirmAction,
        money: money,
        statusClass: statusClass,
        debounce: debounce,
        checkPlate: checkPlate,
        refreshAnomalyBadge: refreshAnomalyBadge,
        renderPager: renderPager
    };
})();
