-- get_hotel_policies.sql
-- Fetches all hotel documents (FAQs, policies, amenities, services)
-- to inject into Aria's system prompt as factual grounding.

SELECT
    category,
    title,
    content
FROM hotel_documents
ORDER BY category, title;
