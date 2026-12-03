from decimal import Decimal

import pytest
from django.test import override_settings
from django.utils.timezone import now
from django_scopes import scope

from eventyay.base.models import Order, OrderPosition, Product, Question, QuestionAnswer


MODIFIED = 'eventyay.event.order.modified'


@pytest.fixture
def order_data(event, team):
    with scope(organizer=event.organizer, event=event):
        product = Product.objects.create(event=event, name='Ticket', default_price=Decimal('23.00'))
        diet = Question.objects.create(event=event, question='Dietary needs', type=Question.TYPE_STRING)
        diet.products.add(product)
        age = Question.objects.create(event=event, question='Age', type=Question.TYPE_NUMBER)
        age.products.add(product)
        order = Order.objects.create(
            code='INFO1',
            event=event,
            email='buyer@example.com',
            status=Order.STATUS_PAID,
            datetime=now(),
            expires=now(),
            total=Decimal('46.00'),
        )
        first, second = (
            OrderPosition.objects.create(order=order, product=product, price=Decimal('23.00'), positionid=i)
            for i in (1, 2)
        )
        for position in (first, second):
            QuestionAnswer.objects.create(orderposition=position, question=diet, answer='Vegan')
    return {'event': event, 'order': order, 'positions': (first, second), 'diet': diet, 'age': age}


def info_url(data):
    event = data['event']
    return f'/control/event/{event.organizer.slug}/{event.slug}/orders/{data["order"].code}/info'


def answers(data):
    with scope(organizer=data['event'].organizer, event=data['event']):
        return [
            QuestionAnswer.objects.get(orderposition=position, question=data['diet']).answer
            for position in data['positions']
        ]


def modified_logs(data):
    with scope(organizer=data['event'].organizer, event=data['event']):
        return data['order'].all_logentries().filter(action_type=MODIFIED).count()


def post_data(data, diet=('Vegetarian', 'Vegetarian'), age=('', ''), **invoice):
    payload = {}
    for position, diet_answer, age_answer in zip(data['positions'], diet, age):
        payload[f'{position.pk}-question_{data["diet"].pk}'] = diet_answer
        payload[f'{position.pk}-question_{data["age"].pk}'] = age_answer
    payload.update(invoice)
    return payload


@override_settings(SITE_URL='https://testserver')
@pytest.mark.django_db
def test_valid_submission_saves_answers_and_logs(order_data, authenticated_client, allow_all_entitlements):
    response = authenticated_client.post(info_url(order_data), post_data(order_data))

    assert response.status_code == 302
    assert answers(order_data) == ['Vegetarian', 'Vegetarian']
    assert modified_logs(order_data) == 1


@override_settings(SITE_URL='https://testserver')
@pytest.mark.django_db
def test_invalid_invoice_address_keeps_attendee_answers(order_data, authenticated_client, allow_all_entitlements):
    # A US address with a city but no state fails the invoice address form.
    response = authenticated_client.post(
        info_url(order_data),
        post_data(order_data, street='1 Main St', zipcode='12345', city='Springfield', country='US'),
    )

    assert response.status_code == 200
    assert 'state' in response.context['invoice_form'].errors
    assert answers(order_data) == ['Vegan', 'Vegan']
    assert modified_logs(order_data) == 0


@override_settings(SITE_URL='https://testserver')
@pytest.mark.django_db
def test_one_invalid_attendee_form_keeps_the_other_attendee_unchanged(
    order_data, authenticated_client, allow_all_entitlements
):
    response = authenticated_client.post(info_url(order_data), post_data(order_data, age=('', 'not a number')))

    assert response.status_code == 200
    assert answers(order_data) == ['Vegan', 'Vegan']
    assert modified_logs(order_data) == 0
