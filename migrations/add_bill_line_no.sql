-- Run once on existing databases before importing daily bills.
ALTER TABLE bill_items
    ADD COLUMN line_no INT UNSIGNED NOT NULL DEFAULT 0,
    MODIFY COLUMN pretax_amount DECIMAL(23, 12) COMMENT '税前金额',
    DROP INDEX uk_bill_items,
    ADD UNIQUE KEY uk_bill_items (account_id, billing_cycle, instance_id, billing_date, billing_item, line_no);
