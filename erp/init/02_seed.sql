BEGIN;
SET search_path=source;
INSERT INTO services VALUES
(1,'اشتراک مالی','کاربر در ماه',3200000,true),
(2,'اشتراک منابع انسانی','کاربر در ماه',2400000,true),
(3,'استقرار سامانه','روز کارشناسی',85000000,true),
(4,'آموزش کاربران','ساعت',14000000,true),
(5,'پشتیبانی ویژه','ماه',95000000,true),
(6,'انتقال داده','روز کارشناسی',68000000,true),
(7,'اتصال به سامانه‌های دیگر','ساعت',19000000,true),
(8,'پشتیبانی نسخه قدیمی','ماه',51000000,false);
INSERT INTO customers
SELECT i, CASE i WHEN 1 THEN 'آریا گستر' WHEN 2 THEN 'آریا صنعت'
ELSE (ARRAY['داده','پردازش','گسترش','صنایع','بازرگانی'])[(i-1)%5+1]||' '||
(ARRAY['سپهر','باران','آفتاب','کاوش','پارس','بهار','نوین','دنا','زاگرس','الوند'])[((i-1)/5)%10+1]||' '||((i-1)/50+1) END,
(ARRAY['تهران','اصفهان','مشهد','تبریز'])[(i-1)%4+1],
CASE WHEN i%7=1 THEN 'gold' ELSE 'standard' END FROM generate_series(1,300) i;
INSERT INTO invoices
SELECT i,1+abs(hashtextextended(i::text,1)%295),d,d+30,
CASE WHEN i%19=0 THEN 'void' ELSE 'posted' END
FROM (SELECT i,date '2025-01-01'+((i-1)*730/6000) d FROM generate_series(1,6000) i) a;
INSERT INTO lines
SELECT i.id,s.id,1+abs(hashtextextended(i.id::text,s.id)%10),
CASE WHEN issued<'2026-01-01' THEN price_rial*9/10 ELSE price_rial END,
CASE WHEN i.id%3=0 THEN 0 WHEN c.tier='gold' THEN 10 ELSE 5 END
FROM invoices i JOIN customers c ON c.id=i.customer_id
CROSS JOIN generate_series(0,1) k
JOIN services s ON true
WHERE s.id=1+(abs(hashtextextended(i.id::text,2)%7)+k)%7;
WITH totals AS (
SELECT i.id,issued,sum(qty*unit_rial*(100-discount_pct)/100)::bigint total
FROM invoices i JOIN lines ON invoice_id=i.id WHERE status='posted' GROUP BY i.id)
INSERT INTO payments
SELECT id*10+n,id,issued+lag_days,CASE WHEN id%4 IN (1,2) THEN total/2 ELSE total END
FROM totals CROSS JOIN (VALUES(1,7),(2,35)) p(n,lag_days)
WHERE id%4<>0 AND (n=1 OR id%4=2) AND issued+lag_days<=date '2026-12-31';
COMMIT;
