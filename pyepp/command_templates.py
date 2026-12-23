"""
EPP XML command templates
"""

import threading
from typing import Optional
from jinja2 import Environment, DictLoader, Template


HELLO_XML = """<?xml version="1.0" encoding="UTF-8"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <hello/>
</epp>"""

LOGIN_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <login>
      <clID>{{ user }}</clID>
      <pw>{{ password }}</pw>
      {% if new_password %}<newPW>{{ new_password }}</newPW>{% endif %}
      <options>
        <version>1.0</version>
        <lang>en</lang>
      </options>
      <svcs>
        <objURI>urn:ietf:params:xml:ns:domain-1.0</objURI>
        <objURI>urn:ietf:params:xml:ns:contact-1.0</objURI>
        <objURI>urn:ietf:params:xml:ns:host-1.0</objURI>
        <svcExtension>
          <extURI>urn:ietf:params:xml:ns:secDNS-1.1</extURI>
          {% for extension in extensions %}
          {% if extension != 'secDNS-1.1' and extension != 'urn:ietf:params:xml:ns:secDNS-1.1' %}
          {% if extension.startswith('urn:') or '://' in extension %}
          <extURI>{{ extension }}</extURI>
          {% else %}
          <extURI>urn:ietf:params:xml:ns:{{ extension }}</extURI>
          {% endif %}
          {% endif %}
          {% endfor %}
        </svcExtension>
      </svcs>
    </login>
  </command>
</epp>"""

LOGOUT_XML = """<?xml version="1.0" encoding="UTF-8"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
xsi:schemaLocation="urn:ietf:params:xml:ns:epp-1.0 epp-1.0.xsd">
    <command>
        <logout/>
    </command>
</epp>"""

CONTACT_CHECK_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <check>
      <contact:check xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">
      {% for id in ids %}
        <contact:id>{{ id }}</contact:id>
      {% endfor %}
      </contact:check>
    </check>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

CONTACT_INFO_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <info>
      <contact:info xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">
        <contact:id>{{ id }}</contact:id>
      </contact:info>
    </info>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>
"""

CONTACT_CREATE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <create>
      <contact:create xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">
        <contact:id>{{ id }}</contact:id>
          <contact:postalInfo type="{{ type or 'loc' }}">
            <contact:name>{{ name }}</contact:name>
            {% if organization %} <contact:org>{{ organization }}</contact:org> {% endif %}
            <contact:addr>
              {% if street_1 %} <contact:street>{{ street_1 }}</contact:street> {% endif %}
              {% if street_2 %} <contact:street>{{ street_2 }}</contact:street> {% endif %}
              {% if street_3 %} <contact:street>{{ street_3 }}</contact:street> {% endif %}
              <contact:city>{{ city }}</contact:city>
              {% if province %} <contact:sp>{{ province }}</contact:sp> {% endif %}
              {% if postal_code %} <contact:pc>{{ postal_code }}</contact:pc> {% endif %}
              <contact:cc>{{ country_code }}</contact:cc>
           </contact:addr>
         </contact:postalInfo>
         {% if additional_postal_info %}
          <contact:postalInfo type="{{ additional_postal_info.type or 'loc' }}">
            <contact:name>{{ additional_postal_info.name }}</contact:name>
            {% if additional_postal_info.organization %} <contact:org>{{ additional_postal_info.organization }}</contact:org> {% endif %}
            <contact:addr>
              {% if additional_postal_info.street_1 %} <contact:street>{{ additional_postal_info.street_1 }}</contact:street> {% endif %}
              {% if additional_postal_info.street_2 %} <contact:street>{{ additional_postal_info.street_2 }}</contact:street> {% endif %}
              {% if additional_postal_info.street_3 %} <contact:street>{{ additional_postal_info.street_3 }}</contact:street> {% endif %}
              <contact:city>{{ additional_postal_info.city }}</contact:city>
              {% if additional_postal_info.province %} <contact:sp>{{ additional_postal_info.province }}</contact:sp> {% endif %}
              {% if additional_postal_info.postal_code %} <contact:pc>{{ additional_postal_info.postal_code }}</contact:pc> {% endif %}
              <contact:cc>{{ additional_postal_info.country_code }}</contact:cc>
           </contact:addr>
         </contact:postalInfo>
         {% endif %}
         {% if phone %} <contact:voice>{{ phone }}</contact:voice> {% endif %}
         {% if fax %} <contact:fax>{{ fax }}</contact:fax> {% endif %}
         <contact:email>{{ email }}</contact:email>
         <contact:authInfo>
           <contact:pw>{{ password }}</contact:pw>
         </contact:authInfo>
         {% if privacy %}
         {# RFC 5733 §4: name, org, and addr require type="loc" or type="int"; voice, fax, email have no attributes #}
         <contact:disclose flag="0">
           {% for element in privacy %}
           {% if element.type is defined and element.type %}
           <contact:{{ element.name }} type="{{ element.type }}"/>
           {% elif element in ['name', 'org', 'addr'] %}
           <contact:{{ element }} type="{{ postal_type or type or 'loc' }}"/>
           {% else %}
           <contact:{{ element.name if element.name is defined else element }}/>
           {% endif %}
           {% endfor %}
         </contact:disclose>
         {% endif %}
       </contact:create>
    </create>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

CONTACT_DELETE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <delete>
      <contact:delete xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">
        <contact:id>{{ id }}</contact:id>
      </contact:delete>
    </delete>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

CONTACT_UPDATE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <update>
      <contact:update xmlns:contact="urn:ietf:params:xml:ns:contact-1.0">
        <contact:id>{{ id }}</contact:id>
        {% if add_status %}
        <contact:add>
            <contact:status s="{{ add_status }}"/>
        </contact:add>
        {% endif %}
        {% if remove_status %}
        <contact:rem>
            <contact:status s="{{ remove_status }}"/>
        </contact:rem>
        {% endif %}
        {% if postalinfo_change or additional_postalinfo_change or phone or fax or email or password or privacy %}
        <contact:chg>
         {% if postalinfo_change %}
          <contact:postalInfo type="{{ type or 'loc' }}">
            {% if name %} <contact:name>{{ name }}</contact:name> {% endif %}
            {% if organization %} <contact:org>{{ organization }}</contact:org> {% endif %}
            {% if address_change %}
            <contact:addr>
                {% if street_1 is defined and street_1 is not none %} <contact:street>{{ street_1 }}</contact:street> {% endif %}
                {% if street_2 is defined and street_2 is not none %} <contact:street>{{ street_2 }}</contact:street> {% endif %}
                {% if street_3 is defined and street_3 is not none %} <contact:street>{{ street_3 }}</contact:street> {% endif %}
                <contact:city>{{ city }}</contact:city>
                {% if province %} <contact:sp>{{ province }}</contact:sp> {% endif %}
                {% if postal_code %} <contact:pc>{{ postal_code }}</contact:pc> {% endif %}
                <contact:cc>{{ country_code }}</contact:cc>
           </contact:addr>
           {% endif %}
         </contact:postalInfo>
         {% endif %}
         {% if additional_postalinfo_change and additional_postal_info %}
          <contact:postalInfo type="{{ additional_postal_info.type or 'loc' }}">
            {% if additional_postal_info.name %} <contact:name>{{ additional_postal_info.name }}</contact:name> {% endif %}
            {% if additional_postal_info.organization %} <contact:org>{{ additional_postal_info.organization }}</contact:org> {% endif %}
            {% if additional_postal_info.address_change %}
            <contact:addr>
                {% if additional_postal_info.street_1 is defined and additional_postal_info.street_1 is not none %} <contact:street>{{ additional_postal_info.street_1 }}</contact:street> {% endif %}
                {% if additional_postal_info.street_2 is defined and additional_postal_info.street_2 is not none %} <contact:street>{{ additional_postal_info.street_2 }}</contact:street> {% endif %}
                {% if additional_postal_info.street_3 is defined and additional_postal_info.street_3 is not none %} <contact:street>{{ additional_postal_info.street_3 }}</contact:street> {% endif %}
                <contact:city>{{ additional_postal_info.city }}</contact:city>
                {% if additional_postal_info.province %} <contact:sp>{{ additional_postal_info.province }}</contact:sp> {% endif %}
                {% if additional_postal_info.postal_code %} <contact:pc>{{ additional_postal_info.postal_code }}</contact:pc> {% endif %}
                <contact:cc>{{ additional_postal_info.country_code }}</contact:cc>
           </contact:addr>
           {% endif %}
         </contact:postalInfo>
         {% endif %}
         {% if phone %} <contact:voice>{{ phone }}</contact:voice> {% endif %}
         {% if fax %} <contact:fax>{{ fax }}</contact:fax> {% endif %}
         {% if email %} <contact:email>{{ email }}</contact:email> {% endif %}
         {% if password %}
         <contact:authInfo>
           <contact:pw>{{ password }}</contact:pw>
         </contact:authInfo>
         {% endif %}
         {% if privacy %}
         {# RFC 5733 §4: name, org, and addr require type="loc" or type="int"; voice, fax, email have no attributes #}
         <contact:disclose flag="0">
           {% for element in privacy %}
           {% if element.type is defined and element.type %}
           <contact:{{ element.name }} type="{{ element.type }}"/>
           {% elif element in ['name', 'org', 'addr'] %}
           <contact:{{ element }} type="{{ postal_type or type or 'loc' }}"/>
           {% else %}
           <contact:{{ element.name if element.name is defined else element }}/>
           {% endif %}
           {% endfor %}
         </contact:disclose>
         {% endif %}
        </contact:chg>
        {% endif %}
       </contact:update>
    </update>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

DOMAIN_CHECK_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <check>
      <domain:check xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
      {% for domain_name in domain_names %}
        <domain:name>{{ domain_name }}</domain:name>
      {% endfor %}
      </domain:check>
    </check>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

DOMAIN_INFO_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <info>
      <domain:info xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
        <domain:name hosts="all">{{ domain_name }}</domain:name>
        {% if udai %}
        <domain:authInfo>
          <domain:pw>{{ udai }}</domain:pw>
        </domain:authInfo>
        {% endif %}
      </domain:info>
    </info>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

DOMAIN_CREATE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <create>
      <domain:create xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
        <domain:name>{{ domain_name }}</domain:name>
        {% if period %}
        <domain:period unit='y'>{{ period }}</domain:period>
        {% endif %}
        {% if host %}
        <domain:ns>
        {% for ns in host %}
          <domain:hostObj>{{ ns }}</domain:hostObj>
        {% endfor %}
        </domain:ns>
        {% endif %}
        {% if registrant %}
        <domain:registrant>{{ registrant }}</domain:registrant>
        {% endif %}
        {% if admin %}
        {% for a in admin %}
        <domain:contact type="admin">{{ a }}</domain:contact>
        {% endfor %}
        {% endif %}
        {% if tech %}
        {% for t in tech %}
        <domain:contact type="tech">{{ t }}</domain:contact>
        {% endfor %}
        {% endif %}
        {% if billing %}
        {% for b in billing %}
        <domain:contact type="billing">{{ b }}</domain:contact>
        {% endfor %}
        {% endif %}
        <domain:authInfo>
          <domain:pw>{{ password }}</domain:pw>
        </domain:authInfo>
      </domain:create>
    </create>
    {% if dns_sec %}
    <extension>
      <secDNS:create xmlns:secDNS="urn:ietf:params:xml:ns:secDNS-1.1">
        {% for ds in dns_sec %}
        <secDNS:dsData>
          <secDNS:keyTag>{{ ds.get('key_tag') }}</secDNS:keyTag>
          <secDNS:alg>{{ ds.get('algorithm') }}</secDNS:alg>
          <secDNS:digestType>{{ ds.get('digest_type') }}</secDNS:digestType>
          <secDNS:digest>{{ ds.get('digest') }}</secDNS:digest>
          {% if ds.get('dns_key') %}
          <secDNS:keyData>
            <secDNS:flags>{{ ds.get('dns_key').get('flag') }}</secDNS:flags>
            <secDNS:protocol>{{ ds.get('dns_key').get('protocol') }}</secDNS:protocol>
            <secDNS:alg>{{ ds.get('dns_key').get('algorithm') }}</secDNS:alg>
            <secDNS:pubKey>{{ ds.get('dns_key').get('public_key') }}</secDNS:pubKey>
          </secDNS:keyData>
          {% endif %}
        </secDNS:dsData>
        {% endfor %}
      </secDNS:create>
    </extension>
    {% endif %}
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

DOMAIN_DELETE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <delete>
      <domain:delete xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
        <domain:name>{{ domain_name }}</domain:name>
      </domain:delete>
    </delete>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

DOMAIN_RENEW_XML = """<?xml version="1.0" encoding="UTF-8"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <renew>
      <domain:renew xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
        <domain:name>{{ domain_name }}</domain:name>
        <domain:curExpDate>{{ expiry_date }}</domain:curExpDate>
        {% if period %}
        <domain:period unit='y'>{{ period }}</domain:period>
        {% endif %}
      </domain:renew>
    </renew>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

TRANSFER_REQUEST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
<command>
  <transfer op="request">
    <domain:transfer xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
      <domain:name>{{ domain_name }}</domain:name>
      {% if period %}
      <domain:period unit='y'>{{ period }}</domain:period>
      {% endif %}
      <domain:authInfo>
        <domain:pw>{{ password }}</domain:pw>
      </domain:authInfo>
    </domain:transfer>
  </transfer>
  <clTRID>{{ client_transaction_id }}</clTRID>
</command>
</epp>"""

DOMAIN_UPDATE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <update>
      <domain:update xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
        <domain:name>{{ domain_name }}</domain:name>
        {% if add %}
        <domain:add>
          {% for admin in add_admins %}
          <domain:contact type="admin">{{ admin }}</domain:contact>
          {% endfor %}
          {% for tech in add_techs %}
          <domain:contact type="tech">{{ tech }}</domain:contact>
          {% endfor %}
          {% for billing in add_billings %}
          <domain:contact type="billing">{{ billing }}</domain:contact>
          {% endfor %}
          {% for status in add_statuses %}
          <domain:status s="{{ status[0] }}" lang="en">{{ status[1] }}</domain:status>
          {% endfor %}
          {% if add_hosts %}
          <domain:ns>
            {% for host in add_hosts %}
            <domain:hostObj>{{ host }}</domain:hostObj>
            {% endfor %}
          </domain:ns>
          {% endif %}
        </domain:add>
        {% endif %}
        {% if remove %}
        <domain:rem>
          {% for admin in remove_admins %}
          <domain:contact type="admin">{{ admin }}</domain:contact>
          {% endfor %}
          {% for tech in remove_techs %}
          <domain:contact type="tech">{{ tech }}</domain:contact>
          {% endfor %}
          {% for billing in remove_billings %}
          <domain:contact type="billing">{{ billing }}</domain:contact>
          {% endfor %}
          {% for status in remove_statuses %}
          <domain:status s="{{ status }}" />
          {% endfor %}
          {% if remove_hosts %}
          <domain:ns>
            {% for host in remove_hosts %}
            <domain:hostObj>{{ host }}</domain:hostObj>
            {% endfor %}
          </domain:ns>
          {% endif %}
        </domain:rem>
        {% endif %}
        {% if change %}
        <domain:chg>
          {% if registrant %}
          <domain:registrant>{{ registrant }}</domain:registrant>
          {% endif %}
          {% if password %}
          <domain:authInfo>
            <domain:pw>{{ password }}</domain:pw>
          </domain:authInfo>
          {% endif %}
        </domain:chg>
        {% endif %}
      </domain:update>
    </update>
    {% if add_dns_sec or remove_dns_sec or remove_all_dns_sec %}
    <extension>
      <secDNS:update xmlns:secDNS="urn:ietf:params:xml:ns:secDNS-1.1">
        {# RFC 5910 §4.2: <secDNS:rem> MUST precede <secDNS:add> per schema sequence #}
        {% if remove_all_dns_sec or remove_dns_sec %}
        <secDNS:rem>
          {% if remove_all_dns_sec %}
          <secDNS:all>true</secDNS:all>
          {% else %}
          {% for ds in remove_dns_sec %}
          <secDNS:dsData>
            <secDNS:keyTag>{{ ds.get('key_tag') }}</secDNS:keyTag>
            <secDNS:alg>{{ ds.get('algorithm') }}</secDNS:alg>
            <secDNS:digestType>{{ ds.get('digest_type') }}</secDNS:digestType>
            <secDNS:digest>{{ ds.get('digest') }}</secDNS:digest>
            {% if ds.get('dns_key') %}
            <secDNS:keyData>
              <secDNS:flags>{{ ds.get('dns_key').get('flag') }}</secDNS:flags>
              <secDNS:protocol>{{ ds.get('dns_key').get('protocol') }}</secDNS:protocol>
              <secDNS:alg>{{ ds.get('dns_key').get('algorithm') }}</secDNS:alg>
              <secDNS:pubKey>{{ ds.get('dns_key').get('public_key') }}</secDNS:pubKey>
            </secDNS:keyData>
            {% endif %}
          </secDNS:dsData>
          {% endfor %}
          {% endif %}
        </secDNS:rem>
        {% endif %}
        {% if add_dns_sec %}
        <secDNS:add>
          {% for ds in add_dns_sec %}
          <secDNS:dsData>
            <secDNS:keyTag>{{ ds.get('key_tag') }}</secDNS:keyTag>
            <secDNS:alg>{{ ds.get('algorithm') }}</secDNS:alg>
            <secDNS:digestType>{{ ds.get('digest_type') }}</secDNS:digestType>
            <secDNS:digest>{{ ds.get('digest') }}</secDNS:digest>
            {% if ds.get('dns_key') %}
            <secDNS:keyData>
              <secDNS:flags>{{ ds.get('dns_key').get('flag') }}</secDNS:flags>
              <secDNS:protocol>{{ ds.get('dns_key').get('protocol') }}</secDNS:protocol>
              <secDNS:alg>{{ ds.get('dns_key').get('algorithm') }}</secDNS:alg>
              <secDNS:pubKey>{{ ds.get('dns_key').get('public_key') }}</secDNS:pubKey>
            </secDNS:keyData>
            {% endif %}
          </secDNS:dsData>
          {% endfor %}
        </secDNS:add>
        {% endif %}
      </secDNS:update>
    </extension>
    {% endif %}
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

DOMAIN_RESTORE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
 <command>
   <update>
     <domain:update xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
       <domain:name>{{ domain_name }}</domain:name>
       <domain:chg/>
     </domain:update>
   </update>
   <extension>
     <rgp:update xmlns:rgp="urn:ietf:params:xml:ns:rgp-1.0">
       <rgp:restore op="request"/>
     </rgp:update>
   </extension>
   <clTRID>{{ client_transaction_id }}</clTRID>
 </command>
</epp>"""

DOMAIN_RESTORE_REPORT_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
 <command>
   <update>
     <domain:update xmlns:domain="urn:ietf:params:xml:ns:domain-1.0">
       <domain:name>{{ domain_name }}</domain:name>
       <domain:chg/>
     </domain:update>
   </update>
   <extension>
       <rgp:update xmlns:rgp="urn:ietf:params:xml:ns:rgp-1.0">
          <rgp:restore op="report">
              <rgp:report>
                 <rgp:preData>{{ pre_data }}</rgp:preData>
                  <rgp:postData>{{ post_data }}</rgp:postData>
                  <rgp:delTime>{{ delete_datetime }}</rgp:delTime>
                  <rgp:resTime>{{ restore_datetime }}</rgp:resTime>
                  <rgp:resReason>{{restore_reason }}</rgp:resReason>
                  <rgp:statement>{{ statement_1 }}</rgp:statement>
                  <rgp:statement>{{ statement_2 }}</rgp:statement>
                  <rgp:other>{{ other }}</rgp:other>
                </rgp:report>
             </rgp:restore>
       </rgp:update>
   </extension>
   <clTRID>{{ client_transaction_id }}</clTRID>
 </command>
</epp>"""

HOST_CHECK_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <check>
      <host:check xmlns:host="urn:ietf:params:xml:ns:host-1.0">
        {% for host_name in host_names %}
        <host:name>{{ host_name }}</host:name>
        {% endfor %}
      </host:check>
    </check>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

HOST_INFO_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
 <command>
   <info>
     <host:info xmlns:host="urn:ietf:params:xml:ns:host-1.0">
       <host:name>{{ host_name }}</host:name>
     </host:info>
   </info>
   <clTRID>{{ client_transaction_id }}</clTRID>
 </command>
</epp>"""

HOST_CREATE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <create>
      <host:create
       xmlns:host="urn:ietf:params:xml:ns:host-1.0">
        <host:name>{{ host_name }}</host:name>
        {% for addr in address %}
        <host:addr ip="{{ addr.ip }}">{{ addr.address }}</host:addr>
        {% endfor %}
      </host:create>
    </create>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""


HOST_DELETE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
 <command>
   <delete>
     <host:delete xmlns:host="urn:ietf:params:xml:ns:host-1.0">
       <host:name>{{ host_name }}</host:name>
     </host:delete>
   </delete>
   <clTRID>{{ client_transaction_id }}</clTRID>
 </command>
</epp>"""

HOST_UPDATE_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
 <command>
   <update>
     <host:update xmlns:host="urn:ietf:params:xml:ns:host-1.0">
       <host:name>{{ host_name }}</host:name>
       {% if add %}
       <host:add>
        {% for addr in add_ip_address %}
        <host:addr ip="{{ addr.ip }}">{{ addr.address }}</host:addr>
        {% endfor %}
        {% for s in add_status %}
         <host:status s="{{ s }}"/>
        {% endfor %}
       </host:add>
       {% endif %}
       {% if remove %}
       <host:rem>
        {% for addr in remove_ip_address %}
        <host:addr ip="{{ addr.ip }}">{{ addr.address }}</host:addr>
        {% endfor %}
        {% for s in remove_status %}
         <host:status s="{{ s }}"/>
        {% endfor %}
       </host:rem>
       {% endif %}
       {% if change %}
       <host:chg>
         <host:name>{{ new_host_name }}</host:name>
       </host:chg>
       {% endif %}
     </host:update>
   </update>
   <clTRID>{{ client_transaction_id }}</clTRID>
 </command>
</epp>"""

POLL_REQUEST_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
    <epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
      <command>
        <poll op="req"/>
        <clTRID>{{ client_transaction_id }}</clTRID>
      </command>
    </epp>"""

POLL_ACK_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<epp xmlns="urn:ietf:params:xml:ns:epp-1.0">
  <command>
    <poll msgID="{{ message_id }}" op="ack"/>
    <clTRID>{{ client_transaction_id }}</clTRID>
  </command>
</epp>"""

TEMPLATES: dict[str, str] = {
    "HELLO": HELLO_XML,
    "LOGIN": LOGIN_XML,
    "LOGOUT": LOGOUT_XML,
    "CONTACT_CHECK": CONTACT_CHECK_XML,
    "CONTACT_INFO": CONTACT_INFO_XML,
    "CONTACT_CREATE": CONTACT_CREATE_XML,
    "CONTACT_DELETE": CONTACT_DELETE_XML,
    "CONTACT_UPDATE": CONTACT_UPDATE_XML,
    "DOMAIN_CHECK": DOMAIN_CHECK_XML,
    "DOMAIN_INFO": DOMAIN_INFO_XML,
    "DOMAIN_CREATE": DOMAIN_CREATE_XML,
    "DOMAIN_DELETE": DOMAIN_DELETE_XML,
    "DOMAIN_RENEW": DOMAIN_RENEW_XML,
    "TRANSFER_REQUEST": TRANSFER_REQUEST_XML,
    "DOMAIN_UPDATE": DOMAIN_UPDATE_XML,
    "DOMAIN_RESTORE": DOMAIN_RESTORE_XML,
    "DOMAIN_RESTORE_REPORT": DOMAIN_RESTORE_REPORT_XML,
    "HOST_CHECK": HOST_CHECK_XML,
    "HOST_INFO": HOST_INFO_XML,
    "HOST_CREATE": HOST_CREATE_XML,
    "HOST_DELETE": HOST_DELETE_XML,
    "HOST_UPDATE": HOST_UPDATE_XML,
    "POLL_REQUEST": POLL_REQUEST_XML,
    "POLL_ACK": POLL_ACK_XML,
}

# Also support keys with _XML suffix (e.g. "DOMAIN_CHECK_XML")
for _name, _xml_content in list(TEMPLATES.items()):
    TEMPLATES[f"{_name}_XML"] = _xml_content

template_engine = Environment(
    loader=DictLoader(TEMPLATES),
    trim_blocks=True,
    lstrip_blocks=True,
    autoescape=True,
)

TEMPLATE_CACHE: dict[str, Template] = {}
_STATIC_CACHE_KEYS: set[str] = set()
_CACHE_LOCK = threading.Lock()
_MAX_DYNAMIC_CACHE_SIZE = 500


def _init_template_cache() -> None:
    """Pre-compile all standard templates into TEMPLATE_CACHE."""
    for name, xml_str in TEMPLATES.items():
        compiled = template_engine.get_template(name)
        TEMPLATE_CACHE[name] = compiled
        TEMPLATE_CACHE[xml_str] = compiled
        _STATIC_CACHE_KEYS.add(name)
        _STATIC_CACHE_KEYS.add(xml_str)


_init_template_cache()


def get_compiled_template(cmd: str, cache_key: Optional[str] = None) -> Template:
    """Retrieve a compiled Jinja2 template from cache or compile it.

    Predefined templates (and custom templates with an explicit safe cache_key)
    are retrieved from or stored in TEMPLATE_CACHE.
    Caller-provided raw XML strings without an explicit cache_key are compiled
    on-the-fly and never cached, preventing credentials (<authInfo>, passwords)
    from being retained in the shared cache.

    :param cmd: Template name or raw XML template string
    :param cache_key: Optional safe identifier to opt-in to caching for custom templates
    :return: Compiled Jinja2 Template
    """
    lookup_key = cache_key or cmd
    template = TEMPLATE_CACHE.get(lookup_key)
    if template is not None:
        return template

    if cache_key is not None or cmd in TEMPLATES:
        with _CACHE_LOCK:
            template = TEMPLATE_CACHE.get(lookup_key)
            if template is not None:
                return template

            dynamic_keys = [k for k in TEMPLATE_CACHE if k not in _STATIC_CACHE_KEYS]
            if len(dynamic_keys) >= _MAX_DYNAMIC_CACHE_SIZE:
                for k in dynamic_keys[: len(dynamic_keys) // 2 + 1]:
                    TEMPLATE_CACHE.pop(k, None)

            if cmd in TEMPLATES:
                template = template_engine.get_template(cmd)
            else:
                template = template_engine.from_string(cmd)

            TEMPLATE_CACHE[lookup_key] = template
            return template

    return template_engine.from_string(cmd)


def clear_template_cache() -> None:
    """Clear the dynamic template cache and re-initialize static templates."""
    with _CACHE_LOCK:
        TEMPLATE_CACHE.clear()
        _STATIC_CACHE_KEYS.clear()
        _init_template_cache()
