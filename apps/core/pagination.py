"""Server-side pagination for card lists (tables paginate in the browser with DataTables; both use 15 per page)."""
from django.core.paginator import Paginator

PER_PAGE = 15


def paginate(request, queryset, per_page=PER_PAGE):
    """Returns ``(page_obj, pager)``; ``pager`` feeds ``_pager.html`` (numbers with gaps, plus the query string to keep)."""
    paginator = Paginator(queryset, per_page)
    page = paginator.get_page(request.GET.get('page'))  # junk / out-of-range values fall back to a valid page
    n, last = page.number, paginator.num_pages
    shown = sorted({1, last, *range(max(1, n - 1), min(last, n + 1) + 1)})
    numbers, prev = [], 0
    for i in shown:
        if i - prev > 1:
            numbers.append(None)  # gap
        numbers.append(i)
        prev = i
    keep = request.GET.copy()
    keep.pop('page', None)
    return page, {'page': page, 'numbers': numbers, 'query': keep.urlencode(), 'multiple': last > 1,
                  'first': page.start_index() if paginator.count else 0, 'last': page.end_index(), 'total': paginator.count}
